"""Constants for the canonical perception-check seam (#2997).

``resolve_perception_check`` (``world.checks.perception_services``) is the ONE
perception check every perceive-the-real mechanic resolves through — see
``docs/systems/scenes.md``'s "Perception & altered reality" section. A caller names a level
and a difficulty word (#5405), so no point values are kept here.
"""

PERCEPTION_CHECK_TYPE_NAME = "Perception"
"""Name of the seeded, stat-only CheckType ``resolve_perception_check`` rolls.

Seeded (PERCEPTION stat, weight 1.0, no skill leg — the AD&D-style "one
passive perception roll" the ratified spec calls for, deliberately simpler
than the stat+skill Search/Identification checks) by
``world.seeds.investigation_checks.ensure_perception_check``.
"""
