"""Serializers for help entries (#5346)."""

from __future__ import annotations

from typing import Any

from evennia.help.models import HelpEntry
from rest_framework import serializers

from world.help.models import HelpTextVersion
from world.help.services import name_conflict

_NAME_TAKEN = 'Another help entry already answers to "{name}".'
_MAX_NAME_LENGTH = 255


class HelpEntryListSerializer(serializers.ModelSerializer):
    """What a page needs to link a word: the names it answers to and the mouse-over text.

    ``aliases`` and ``hover_text`` come from the view's context (one query each for the
    whole list), never per row.
    """

    name = serializers.CharField(source="db_key", read_only=True)
    category = serializers.CharField(source="db_help_category", read_only=True)
    aliases = serializers.SerializerMethodField()
    hover_text = serializers.SerializerMethodField()

    class Meta:
        model = HelpEntry
        fields = ["id", "name", "category", "aliases", "hover_text"]
        read_only_fields = fields

    def get_aliases(self, obj: HelpEntry) -> list[str]:
        return self.context["aliases"].get(obj.pk, [])

    def get_hover_text(self, obj: HelpEntry) -> str:
        return self.context["hover_texts"].get(obj.pk, "")


class HelpEntryDetailSerializer(HelpEntryListSerializer):
    """One entry with its main text, the text telnet ``help`` prints."""

    text = serializers.CharField(source="db_entrytext", read_only=True)

    class Meta(HelpEntryListSerializer.Meta):
        fields = [*HelpEntryListSerializer.Meta.fields, "text"]
        read_only_fields = fields


class HelpEntryWriteSerializer(serializers.Serializer):
    """The words of an entry, and nothing else.

    A save from the web writes the name, the two texts and the aliases. It has no
    field for an entry's lock or category, so a request that sends either changes
    neither (owner ruling 2026-11-29). All four are required on every save: a save
    replaces the words it names, so one that left the mouse-over text or the aliases out
    would blank them, and is refused instead.
    """

    name = serializers.CharField(max_length=_MAX_NAME_LENGTH, trim_whitespace=True)
    text = serializers.CharField(allow_blank=True, trim_whitespace=False)
    hover_text = serializers.CharField(allow_blank=True, trim_whitespace=False)
    aliases = serializers.ListField(
        child=serializers.CharField(max_length=_MAX_NAME_LENGTH, trim_whitespace=True),
        allow_empty=True,
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        entry: HelpEntry | None = self.context.get("entry")
        taken = name_conflict([attrs["name"], *attrs["aliases"]], entry=entry)
        if taken is not None:
            raise serializers.ValidationError({"name": _NAME_TAKEN.format(name=taken)})
        return attrs


class HelpTextVersionSerializer(serializers.ModelSerializer):
    """An earlier version of one of an entry's texts."""

    saved_by = serializers.SerializerMethodField()

    class Meta:
        model = HelpTextVersion
        fields = ["id", "field", "text", "created_at", "saved_by"]
        read_only_fields = fields

    def get_saved_by(self, obj: HelpTextVersion) -> str:
        return obj.saved_by.username if obj.saved_by is not None else ""


class RestoreVersionSerializer(serializers.Serializer):
    """Names the earlier version to put back."""

    version = serializers.IntegerField(min_value=1)
