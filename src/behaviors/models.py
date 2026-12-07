from __future__ import annotations

"""Models for reusable behavior packages."""

from collections.abc import Callable
from importlib import import_module
from typing import Any, ClassVar, cast

from django.db import models
from django.utils.functional import cached_property
from evennia.objects.models import ObjectDB

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from evennia_extensions.cached_property import PopsParentRowsMixin


class BehaviorPackageDefinition(SharedMemoryModel):
    """Template describing a reusable behavior package."""

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, null=True)
    service_function_path = models.CharField(
        max_length=255,
        help_text="Python path to the service function for this package.",
    )

    class Meta:
        app_label = "arxii"

    def __str__(self) -> str:
        return str(self.name)

    @cached_property
    def service_function(self) -> Callable[..., Any]:
        """Import and cache the service function."""

        module_path, func_name = cast(str, self.service_function_path).rsplit(".", 1)
        module = import_module(module_path)
        return cast(Callable[..., Any], getattr(module, func_name))

    def get_service_function(self) -> Callable[..., Any]:
        """Return the service function for this package."""

        return self.service_function


class BehaviorPackageInstance(PopsParentRowsMixin, SharedMemoryModel):
    """Active behavior package attached to an object."""

    # The object's ``cached_behavior_packages`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("obj", "cached_behavior_packages")]

    definition = models.ForeignKey(
        BehaviorPackageDefinition,
        on_delete=models.CASCADE,
        related_name="instances",
    )
    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): packages attach to any object — exit locks and
    # stateful item keys in production, not just characters.
    obj = models.ForeignKey(
        ObjectDB,
        on_delete=models.CASCADE,
        related_name="behavior_packages",
    )
    hook = models.CharField(
        max_length=100,
        help_text="Name of the hook where this package applies.",
    )
    data = models.JSONField(blank=True, null=True)

    class Meta:
        app_label = "arxii"

    def __str__(self) -> str:
        definition = cast("BehaviorPackageDefinition", self.definition)
        obj = cast(ObjectDB, self.obj)
        return f"{definition.name} for {obj.key}"

    def get_hook(self, name: str) -> Callable[..., Any] | None:
        """Return the service function for ``name`` if this instance uses it."""

        if name != self.hook:
            return None

        definition = cast("BehaviorPackageDefinition", self.definition)
        return definition.get_service_function()

    def get_from_data(self, key: str) -> Any:
        """Return ``key`` from ``data`` if present and ``data`` is a mapping."""

        if isinstance(self.data, dict):
            data = cast(dict[str, Any], self.data)
            return data.get(key)
        return None
