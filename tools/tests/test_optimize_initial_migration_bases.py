"""A model that inherits from another ``arxii`` model is created after it.

A proxy model has no fields of its own, so its only tie to its parent is the ``bases``
argument of its ``CreateModel``. Django cannot render a model state in which a model's
base is missing. Generation 2 held no such model; ``ArmorTemplate`` and the other
proxies came later.
"""

from __future__ import annotations

import ast

from optimize_initial_migration import rewrite

HEADER = (
    "from django.db import migrations, models\n\n\n"
    "class Migration(migrations.Migration):\n    operations = [\n"
)
FOOTER = "    ]\n"


def _src(*ops: str) -> str:
    return HEADER + "".join(f"        {op},\n" for op in ops) + FOOTER


def _model(name: str) -> str:
    return (
        f'migrations.CreateModel(name="{name}", '
        'fields=[("id", models.AutoField(primary_key=True))])'
    )


def _proxy(name: str, base: str) -> str:
    return (
        f'migrations.CreateModel(name="{name}", fields=[], '
        f'options={{"proxy": True}}, bases=("arxii.{base}",))'
    )


def _fk(owner: str, field: str, target: str) -> str:
    return (
        f'migrations.AddField(model_name="{owner}", name="{field}", '
        f'field=models.ForeignKey(to="arxii.{target}", on_delete=models.CASCADE))'
    )


def _create_order(source: str) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(source)):
        is_create = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        if is_create and node.func.attr == "CreateModel":
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            names.append(ast.literal_eval(kwargs["name"]))
    return names


def test_a_proxy_model_is_created_after_its_base():
    """Regression for #4881. Generation 3 created ``ArmorTemplate`` one chunk before
    ``ItemTemplate``, and the replay stopped with "Cannot resolve bases"."""
    src = _src(
        _proxy("ArmorTemplate", "itemtemplate"),
        _model("ItemTemplate"),
        _model("Material"),
        # ItemTemplate waits on Material, which is created after the proxy, so nothing
        # but the base keeps the proxy from being created first.
        _fk("itemtemplate", "material", "material"),
    )

    out, _stats = rewrite(src, check_only=False)

    order = _create_order(out)
    assert order.index("ItemTemplate") < order.index("ArmorTemplate"), order


def test_a_base_outside_the_app_orders_nothing():
    src = _src(
        'migrations.CreateModel(name="Room", fields=[], bases=("objects.objectdb",))',
        _model("Area"),
    )

    out, _stats = rewrite(src, check_only=False)

    assert _create_order(out) == ["Room", "Area"]
