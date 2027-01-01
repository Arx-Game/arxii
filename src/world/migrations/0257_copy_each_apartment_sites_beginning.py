from django.db import migrations

# seed-data-ok: carries each site's existing Beginning into the new link table.


def copy_to_list(apps, schema_editor):
    """Each site's one Beginning becomes the first on its list (#6202)."""
    ApartmentSite = apps.get_model("arxii", "ApartmentSite")
    link = ApartmentSite.beginnings.through
    link.objects.bulk_create(
        link(apartmentsite_id=site, beginnings_id=beginning)
        for site, beginning in ApartmentSite.objects.filter(
            only_beginning__isnull=False
        ).values_list("pk", "only_beginning_id")
    )


def copy_back(apps, schema_editor):
    """The column holds one Beginning, and a Beginning once: keep the first of each."""
    ApartmentSite = apps.get_model("arxii", "ApartmentSite")
    used = set()
    for site in ApartmentSite.objects.order_by("pk"):
        for beginning in site.beginnings.order_by("pk").values_list("pk", flat=True):
            if beginning not in used:
                used.add(beginning)
                ApartmentSite.objects.filter(pk=site.pk).update(only_beginning_id=beginning)
                break


class Migration(migrations.Migration):
    dependencies = [
        ("arxii", "0256_apartment_sites_hold_many_beginnings"),
    ]

    operations = [
        migrations.RunPython(copy_to_list, copy_back),
    ]
