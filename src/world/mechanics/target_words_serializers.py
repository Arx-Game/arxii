"""Serializers for staff saves of a modifier target's words (#5654)."""

from __future__ import annotations

from rest_framework import serializers

from world.mechanics.levers import LEVER_READING_RELATIONS, default_words
from world.mechanics.models import ModifierTarget
from world.mechanics.terms import term_definition, term_label

#: What ``TargetWordsSerializer`` reads on a target; select them so one row costs one query.
TARGET_WORDS_RELATIONS = (*LEVER_READING_RELATIONS, "target_trait", "target_aspect")

#: A hover text that is the target's own, and so editable from a card.
HOVER_OWNER_TARGET = "target"
HOVER_OWNER_TRAIT = "trait"
HOVER_OWNER_ASPECT = "aspect"


class TargetWordsSerializer(serializers.ModelSerializer):
    """One target's words as the card editor reads them.

    ``default_words`` is what the target reads as while ``player_words`` is blank.
    ``hover_owner`` says whose description a player sees on hover (ruled 2026-10-19): the
    target's own, or the trait's or aspect's it is bound to, named by ``hover_owner_name``.
    Only the target's own is saved here; ``hover_text`` is the text a player sees either way.
    """

    default_words = serializers.SerializerMethodField()
    hover_owner = serializers.SerializerMethodField()
    hover_owner_name = serializers.SerializerMethodField()
    hover_text = serializers.SerializerMethodField()

    class Meta:
        model = ModifierTarget
        fields = [
            "id",
            "name",
            "player_words",
            "default_words",
            "description",
            "hover_owner",
            "hover_owner_name",
            "hover_text",
        ]
        read_only_fields = fields

    def get_default_words(self, obj: ModifierTarget) -> str:
        return default_words(obj, term_label(obj.name))

    def get_hover_owner(self, obj: ModifierTarget) -> str:
        if obj.target_trait_id is not None:
            return HOVER_OWNER_TRAIT
        if obj.target_aspect_id is not None:
            return HOVER_OWNER_ASPECT
        return HOVER_OWNER_TARGET

    def get_hover_owner_name(self, obj: ModifierTarget) -> str:
        if obj.target_trait_id is not None:
            return obj.target_trait.name
        if obj.target_aspect_id is not None:
            return obj.target_aspect.name
        return ""

    def get_hover_text(self, obj: ModifierTarget) -> str:
        return term_definition(obj)


class TargetWordsWriteSerializer(serializers.Serializer):
    """The new words for one target. Never a name, a category or another setting.

    ``description`` is left out by a save that does not show it for editing (the hover text
    of an effect on a statistic, a skill or an aspect belongs to that row), and is then
    left as it is.
    """

    player_words = serializers.CharField(allow_blank=True, max_length=200)
    description = serializers.CharField(allow_blank=True, trim_whitespace=False, required=False)
