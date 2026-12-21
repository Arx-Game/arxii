"""What a rendered admin add or change page would post back, for tests that save it."""

from typing import Any


def page_post_data(page: Any) -> dict[str, Any]:
    """Every value the rendered page would post back, inline rows included."""
    data: dict[str, Any] = {}
    form = page.context["adminform"].form
    for name in form.fields:
        value = form[name].value()
        if value is not None:
            data[name] = value
    for formset in (f.formset for f in page.context["inline_admin_formsets"]):
        management = formset.management_form
        for name in management.fields:
            data[f"{formset.prefix}-{name}"] = management[name].value()
        for inline_form in formset.forms:
            for name in inline_form.fields:
                value = inline_form[name].value()
                if value is not None:
                    data[inline_form.add_prefix(name)] = value
    return data
