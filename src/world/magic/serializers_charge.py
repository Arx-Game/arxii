"""Serializers for the charge a character senses in the room she stands in (#3771).

``charge_block`` is the viewer-relative ``charge`` block of the ``room_state`` frame: the
resonances she senses here (a row each, for the "You sense" panel) and the one-sentence line
the ``look`` command also ends with. It reads only what the viewer perceives, so it never names
a resonance she has not sensed, and it carries band words, never a magnitude.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rest_framework import serializers

from world.magic.services.resonance_charge import charge_line, charge_rows_for

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


class ChargeSenseSerializer(serializers.Serializer):
    """One resonance the viewer senses in this place, and the band its charge reads at."""

    resonance_id = serializers.IntegerField(read_only=True)
    resonance_name = serializers.CharField(read_only=True)
    affinity_name = serializers.CharField(read_only=True)
    step_name = serializers.CharField(read_only=True)
    from_sighting = serializers.BooleanField(
        read_only=True,
        help_text="Sensed by a sighting here, not a resonance she holds: gone when she leaves.",
    )


class ChargeBlockSerializer(serializers.Serializer):
    """The ``charge`` block of a ``room_state`` frame, for one viewer."""

    sensed = ChargeSenseSerializer(many=True, read_only=True)
    line = serializers.CharField(read_only=True, help_text="The look sentence; empty if none.")


def charge_block(character: ObjectDB, room: ObjectDB) -> dict[str, Any]:  # noqa: OBJECTDB_PARAM - a character and a room
    """What ``character`` senses of ``room``'s charge, as the frame carries it."""
    senses = charge_rows_for(character, room)
    return dict(ChargeBlockSerializer({"sensed": senses, "line": charge_line(senses)}).data)
