"""A layout's gate belongs to the one way it was drawn on."""

from django.test import TestCase
from evennia import create_object

from world.areas.positioning.models import Position
from world.areas.positioning.services import (
    add_blueprint_position,
    connect_blueprint_positions,
    create_blueprint,
    edge_between,
    instantiate_blueprint,
)
from world.mechanics.factories import ChallengeTemplateFactory


class InstantiateBlueprintGatedEdgeTests(TestCase):
    """instantiate_blueprint must mint a live ChallengeInstance for gated edges."""

    def setUp(self):
        self.room = create_object("typeclasses.rooms.Room", key="GatedTestRoom", nohome=True)
        self.bp = create_blueprint("Chasm")
        near = add_blueprint_position(self.bp, "Near Side")
        far = add_blueprint_position(self.bp, "Far Side")
        overlook = add_blueprint_position(self.bp, "Overlook")
        connect_blueprint_positions(near, far, gating_challenge_template=ChallengeTemplateFactory())
        connect_blueprint_positions(near, overlook)

    def test_ungated_edge_in_same_blueprint_stays_ungated(self):
        """Regression guard: gating one edge must not gate its sibling edge."""
        instantiate_blueprint(self.bp, self.room)
        near_live = Position.objects.get(room=self.room, name="Near Side")
        overlook_live = Position.objects.get(room=self.room, name="Overlook")
        ungated_live_edge = edge_between(near_live, overlook_live)

        self.assertIsNotNone(ungated_live_edge)
        self.assertIsNone(ungated_live_edge.gating_challenge_id)
