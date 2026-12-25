"""Staff pages for apartment sites and their templates (#5819)."""

from django.contrib import admin

from world.apartments.models import ApartmentSite, ApartmentTemplate
from world.apartments.services import apply_template


class ApartmentTemplateInline(admin.TabularInline):
    model = ApartmentTemplate
    extra = 0
    max_num = 3


@admin.register(ApartmentSite)
class ApartmentSiteAdmin(admin.ModelAdmin):
    list_display = ["__str__", "circle"]
    list_select_related = ["circle__objectdb", "beginnings", "mission_template"]
    raw_id_fields = ["circle"]
    autocomplete_fields = ["beginnings", "mission_template"]
    inlines = [ApartmentTemplateInline]

    def save_related(self, request, form, formsets, change) -> None:
        super().save_related(request, form, formsets, change)
        site = form.instance
        site.forget_templates()
        for template in site.cached_templates.values():
            apply_template(template)
