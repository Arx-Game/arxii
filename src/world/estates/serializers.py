"""DRF serializers for estates (#1985).

Validation mirrors ``Bequest.clean()`` — DRF never calls model ``clean()`` on
save, so the kind/target coherence rules live in both places deliberately.
Every write goes through ``_check_will_writable``: the will's character is one the
account may play (or the account is staff), and no settlement window exists yet.
"""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from web.api.permissions import account_may_play
from world.character_sheets.models import CharacterSheet
from world.estates.constants import BequestKind
from world.estates.models import Bequest, EstateClaim, EstateSettlement, Will, WillExecutor
from world.estates.services import will_is_frozen

# Extracted to satisfy S1192.
WILL_SEALED_MSG = "That will is sealed; its estate is being settled."


def _check_will_writable(
    serializer: serializers.ModelSerializer, sheet: CharacterSheet, field: str
) -> None:
    """Refuse a write to ``sheet``'s will by anyone but its player or staff, or once sealed.

    ``field`` is the request field that named the will, which carries the refusal (#5690).
    """
    user = serializer.context["request"].user
    if not user.is_staff and not account_may_play(user, sheet.pk):
        raise serializers.ValidationError({field: "Only this character's player can do that."})
    if will_is_frozen(sheet):
        raise serializers.ValidationError(WILL_SEALED_MSG)


# A row of one will: an executor or a bequest. A comment and not a docstring, because the
# generated API schema would print a docstring as the description of both subclasses.
class _WillRowSerializer(serializers.ModelSerializer):
    def validate_will(self, will: Will) -> Will:
        """The will the row is made for. A saved row keeps its own, whatever an edit names."""
        return self.instance.will if self.instance else will

    def validate(self, attrs: dict) -> dict:
        will = self.instance.will if self.instance else attrs["will"]
        _check_will_writable(self, will.character_sheet, "will")
        return attrs


class WillExecutorSerializer(_WillRowSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True)

    class Meta:
        model = WillExecutor
        fields = ["id", "will", "persona", "persona_name"]


class BequestSerializer(_WillRowSerializer):
    class Meta:
        model = Bequest
        fields = [
            "id",
            "will",
            "order",
            "kind",
            "item",
            "building",
            "business",
            "amount",
            "recipient_persona",
            "recipient_organization",
        ]

    _KIND_TARGET_FIELD = {
        BequestKind.SPECIFIC_ITEM: "item",
        BequestKind.BUILDING: "building",
        BequestKind.BUSINESS: "business",
    }
    _PERSONA_ONLY_KINDS = frozenset(
        {BequestKind.SPECIFIC_ITEM, BequestKind.BUSINESS, BequestKind.WRITINGS}
    )

    def validate(self, attrs: dict) -> dict:
        """Check that the will may be written, then the kind/target coherence rules."""
        attrs = super().validate(attrs)
        self._validate_kind_target_coherence(attrs, self._value(attrs, "will"))
        return attrs

    def _value(self, attrs: dict, field: str) -> Any:
        """Read ``field`` from incoming attrs, falling back to the instance."""
        if field in attrs:
            return attrs[field]
        return getattr(self.instance, field) if self.instance else None

    def _validate_kind_target_coherence(self, attrs: dict, will: Any) -> None:
        """Enforce kind/target, amount, recipient, and ownership rules."""
        kind = self._value(attrs, "kind")
        target_field = self._KIND_TARGET_FIELD.get(kind)
        self._validate_target_fields(attrs, kind, target_field)
        self._validate_amount(kind, attrs)
        self._validate_recipient(kind, attrs, will)

    def _validate_target_fields(self, attrs: dict, kind: Any, target_field: str | None) -> None:
        """Each kind requires its target field set and all others unset."""
        for field in ("item", "building", "business"):
            value = self._value(attrs, field)
            if field == target_field and value is None:
                raise serializers.ValidationError({field: f"A {kind} bequest requires {field}."})
            if field != target_field and value is not None:
                raise serializers.ValidationError({field: f"A {kind} bequest may not set {field}."})

    def _validate_amount(self, kind: Any, attrs: dict) -> None:
        """Coin bequests require a positive amount; others carry none."""
        amount = self._value(attrs, "amount") or 0
        if kind == BequestKind.COIN_AMOUNT and amount == 0:
            raise serializers.ValidationError({"amount": "A coin bequest requires an amount."})
        if kind != BequestKind.COIN_AMOUNT and amount != 0:
            raise serializers.ValidationError({"amount": f"A {kind} bequest carries no amount."})

    def _validate_recipient(self, kind: Any, attrs: dict, will: Any) -> None:
        """Enforce exactly-one-recipient, persona-only kinds, and item ownership."""
        persona = self._value(attrs, "recipient_persona")
        org = self._value(attrs, "recipient_organization")
        if (persona is None) == (org is None):
            raise serializers.ValidationError("Exactly one recipient (character or organization).")  # noqa: EM101, TRY003
        if kind in self._PERSONA_ONLY_KINDS and org is not None:
            raise serializers.ValidationError(
                {"recipient_organization": f"A {kind} bequest needs a character recipient."}
            )
        if kind == BequestKind.SPECIFIC_ITEM:
            item = self._value(attrs, "item")
            if item is not None and item.holder_character_sheet_id != will.character_sheet_id:
                raise serializers.ValidationError({"item": "You can only bequeath what you own."})
            from world.items.services.natural_weapons import is_natural_weapon  # noqa: PLC0415

            if item is not None and is_natural_weapon(item):
                # A natural weapon stays with the body (#4898).
                raise serializers.ValidationError(
                    {"item": "That is part of the body and cannot be bequeathed."}
                )


class WillSerializer(serializers.ModelSerializer):
    bequests = BequestSerializer(many=True, read_only=True)
    executors = WillExecutorSerializer(many=True, read_only=True)
    is_frozen = serializers.SerializerMethodField()

    class Meta:
        model = Will
        fields = [
            "id",
            "character_sheet",
            "testament_text",
            "updated_at",
            "bequests",
            "executors",
            "is_frozen",
        ]
        read_only_fields = ["updated_at"]

    def get_is_frozen(self, obj: Any) -> bool:
        return will_is_frozen(obj.character_sheet)

    def validate_character_sheet(self, sheet: CharacterSheet) -> CharacterSheet:
        """Whose will it is. A saved will keeps its own character, whatever an edit names."""
        return self.instance.character_sheet if self.instance else sheet

    def validate(self, attrs: dict) -> dict:
        sheet = self.instance.character_sheet if self.instance else attrs["character_sheet"]
        _check_will_writable(self, sheet, "character_sheet")
        return attrs


class EstateClaimSerializer(serializers.ModelSerializer):
    item_name = serializers.SerializerMethodField()

    class Meta:
        model = EstateClaim
        fields = ["id", "settlement", "item", "item_name", "created_at"]

    def get_item_name(self, obj: Any) -> str:
        game_object = obj.item.game_object
        return game_object.db_key if game_object is not None else "a lost possession"


class EstateSettlementSerializer(serializers.ModelSerializer):
    deceased_name = serializers.SerializerMethodField()

    class Meta:
        model = EstateSettlement
        fields = [
            "id",
            "character_sheet",
            "deceased_name",
            "opened_at",
            "deadline",
            "status",
            "settled_via",
            "settled_at",
        ]

    def get_deceased_name(self, obj: Any) -> str:
        return str(obj.character_sheet)
