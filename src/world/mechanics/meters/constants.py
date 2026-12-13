"""Choices for meter rules."""

from django.db import models


class Direction(models.TextChoices):
    """Which way a movement must run for a milestone or an outcome to count."""

    UP = "up", "Up"
    DOWN = "down", "Down"
    ABOVE = "above", "Above"
    BELOW = "below", "Below"
    BOTH = "both", "Both"
