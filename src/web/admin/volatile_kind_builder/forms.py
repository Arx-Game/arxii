"""Forms for the Volatile object kind builder (#4154).

Every form here is a plain ``Form``, never a ``ModelForm``: validating one writes
nothing onto an identity-mapped ``Property``, ``PropertyDetonation`` or ``Application``
(ADR-0008). The view assigns the cleaned values itself, after every form is valid and
inside the save's transaction. Number and text fields come from the model's own
columns, so a field accepts exactly what its column does.
"""

from __future__ import annotations

from django import forms
from django.db.models import Model
from django.forms.formsets import BaseFormSet, formset_factory

from actions.models import ConsequencePool
from core.identifier_dashes import contains_dash
from world.conditions.models import CapabilityType
from world.mechanics.models import (
    Application,
    ChallengeTemplate,
    Property,
    PropertyCategory,
    PropertyDetonation,
)

APPLICATIONS_PREFIX = "apps"
DASH_ERROR = "A name cannot contain an em or en dash; use a hyphen."


def _model_field(model: type[Model], name: str, **kwargs: object) -> forms.Field:
    """A form field built from the model column, with its validators and limits."""
    return model._meta.get_field(name).formfield(**kwargs)  # noqa: SLF001


def _clean_name(value: str) -> str:
    if contains_dash(value):
        raise forms.ValidationError(DASH_ERROR)
    return value


class PropertyForm(forms.Form):
    """The property: name, category, short description."""

    name = _model_field(
        Property,
        "name",
        label="Property name",
        help_text="A GM or mission attaches this to an object to make it volatile.",
    )
    category = forms.ModelChoiceField(
        queryset=PropertyCategory.objects.none(), empty_label="Choose a category"
    )
    description = _model_field(
        Property,
        "description",
        label="Short description",
        widget=forms.Textarea(attrs={"rows": 2}),
        required=False,
    )

    def __init__(self, *args: object, property_pk: int | None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.property_pk = property_pk
        self.fields["category"].queryset = PropertyCategory.objects.order_by("name")

    def clean_name(self) -> str:
        name = _clean_name(self.cleaned_data["name"].strip())
        taken = Property.objects.filter(name=name)
        if self.property_pk is not None:
            taken = taken.exclude(pk=self.property_pk)
        if taken.exists():
            msg = "A property with this name already exists."
            raise forms.ValidationError(msg)
        return name


class DetonationForm(forms.Form):
    """When it goes off: the consequence pool and the amplify percent."""

    consequence_pool = forms.ModelChoiceField(
        queryset=ConsequencePool.objects.none(),
        empty_label="Choose a pool",
        help_text=(
            "Graded by the setter's check outcome. For a non-technique trigger, its damage "
            "effects hit each enemy at the spot. For a technique trigger, its damage effects "
            "are skipped and the cast's damage is used instead. Its other effects (cut a "
            "path, change the spot, a condition) apply either way. Only enemies are caught. "
            "Every detonation is one-shot, and the object is spent."
        ),
    )
    amplify_percent = _model_field(
        PropertyDetonation,
        "amplify_percent",
        label="Amplify percent",
        help_text=(
            "For a technique trigger only: the multiplier on each enemy's cast damage. "
            "100 = the same damage the cast would do; 150 = 1.5 times."
        ),
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.fields["consequence_pool"].queryset = ConsequencePool.objects.order_by("name")


class ApplicationRowForm(forms.Form):
    """One application: a capability, its name and its default challenge template.

    ``application`` carries the saved row's pk (blank for an added row), so a row is
    tied to its Application by id, never by its position in the page.
    """

    application = forms.IntegerField(required=False, widget=forms.HiddenInput)
    capability = forms.ModelChoiceField(
        queryset=CapabilityType.objects.none(), empty_label="Choose a capability"
    )
    name = _model_field(Application, "name", label="Name")
    default_template = forms.ModelChoiceField(
        queryset=ChallengeTemplate.objects.none(),
        required=False,
        empty_label="No default challenge",
        label="Default challenge",
        help_text=(
            "Effects authored on this challenge's own success also apply when the object "
            "is set off, on top of the detonation pool."
        ),
    )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.fields["capability"].queryset = CapabilityType.objects.order_by("name")
        self.fields["default_template"].queryset = ChallengeTemplate.objects.order_by("name")

    def clean_name(self) -> str:
        return _clean_name(self.cleaned_data["name"].strip())


class BaseApplicationFormSet(BaseFormSet):
    """The applications of one property: saved rows plus a blank one to add.

    ``property_pk`` is the property's pk (``None`` while it is being made) and
    ``own_ids`` the pks of the Applications it already has.
    """

    def __init__(
        self, *args: object, property_pk: int | None, own_ids: set[int], **kwargs: object
    ) -> None:
        super().__init__(*args, **kwargs)
        self.property_pk = property_pk
        self.own_ids = own_ids

    def clean(self) -> None:
        super().clean()
        if any(self.errors):
            return
        seen_ids: set[int] = set()
        seen_keys: set[tuple[int, str]] = set()
        for form in self.forms:
            if not form.has_changed() and not form.initial:
                continue
            data = form.cleaned_data
            if not data:
                continue
            self._check_row(form, data, seen_ids, seen_keys)

    def _check_row(
        self,
        form: ApplicationRowForm,
        data: dict[str, object],
        seen_ids: set[int],
        seen_keys: set[tuple[int, str]],
    ) -> None:
        pk = data.get("application")
        if pk is not None and (pk not in self.own_ids or pk in seen_ids):
            form.add_error(None, "This application is not one of this property's.")
            return
        if pk is not None:
            seen_ids.add(pk)
        template = data.get("default_template")
        if template is not None and not template.approaches.exists():
            # The save gives this application an approach on the template, copying the
            # check type of one it already has (#4154).
            form.add_error(
                "default_template",
                f"{template.name} has no approach to copy a check type from. Give it one first.",
            )
            return
        key = (data["capability"].pk, data["name"])
        if key in seen_keys:
            form.add_error("name", "Two applications of one capability cannot share a name.")
            return
        seen_keys.add(key)
        taken = Application.objects.filter(
            capability=data["capability"], target_property_id=self.property_pk, name=data["name"]
        )
        if pk is not None:
            taken = taken.exclude(pk=pk)
        if self.property_pk is not None and taken.exists():
            form.add_error("name", "This capability already has an application with that name.")

    def changed_rows(self) -> list[ApplicationRowForm]:
        """The valid forms that carry an application: saved rows and filled added rows."""
        return [
            form
            for form in self.forms
            if form.cleaned_data and (form.initial or form.has_changed())
        ]


ApplicationFormSet = formset_factory(
    ApplicationRowForm, formset=BaseApplicationFormSet, extra=1, can_delete=False
)
