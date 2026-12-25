"""Staff pages for apartment sites and their templates (#5819)."""

from django.contrib import admin

from world.admin_utils import OneRowPerFormSet
from world.apartments.models import ApartmentSite, ApartmentTemplate
from world.apartments.services import apply_template, reapply_piece

#: The template field whose change leaves the old piece's rooms to be read again.
_PIECE = "piece"


class ApartmentTemplateInline(admin.TabularInline):
    model = ApartmentTemplate
    formset = OneRowPerFormSet
    extra = 0
    max_num = 3


@admin.register(ApartmentSite)
class ApartmentSiteAdmin(admin.ModelAdmin):
    list_display = ["__str__", "circle"]
    list_select_related = ["circle__objectdb", "beginnings", "mission_template"]
    autocomplete_fields = ["circle", "beginnings", "mission_template"]
    inlines = [ApartmentTemplateInline]

    def save_related(self, request, form, formsets, change) -> None:
        super().save_related(request, form, formsets, change)
        site = form.instance
        site.forget_templates()
        for formset in formsets:
            # A piece whose row was deleted, or moved to another piece, is read again.
            left = [row.piece for row in formset.deleted_objects]
            left += [
                inline.initial[_PIECE]
                for inline in formset.forms
                if _PIECE in inline.changed_data and inline.initial.get(_PIECE)
            ]
            for piece in left:
                reapply_piece(site, piece)
            for template in [*formset.new_objects, *(row for row, _ in formset.changed_objects)]:
                apply_template(template)
