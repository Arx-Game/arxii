"""A composite foreign key orders its owner after its target, like any other relation.

``world.scenes.fields.CompositeForeignKey`` is an ORM-only relation onto the partitioned
``Interaction`` table (#3979). Django renders a model state only when every relation's
target is in it, so the owner's ``CreateModel`` has to come after the target's.
"""

from __future__ import annotations

import ast

from optimize_initial_migration import rewrite
import pytest

HEADER = (
    "from django.db import migrations, models\n"
    "import world.scenes.fields\n\n\n"
    "class Migration(migrations.Migration):\n    operations = [\n"
)
FOOTER = "    ]\n"


def _src(*ops: str) -> str:
    return HEADER + "".join(f"        {op},\n" for op in ops) + FOOTER


def _model(name: str, *extra_fields: str) -> str:
    fields = ", ".join(('("id", models.AutoField(primary_key=True))', *extra_fields))
    return f'migrations.CreateModel(name="{name}", fields=[{fields}])'


def _relation(field: str, field_type: str, target: str) -> str:
    return f'("{field}", {field_type}(to="arxii.{target}", on_delete=models.DO_NOTHING))'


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


def test_a_composite_foreign_key_owner_is_created_after_its_target():
    """Regression for #4881. Generation 3's first chunk created ``InteractionReadReceipt``
    27 chunks before ``Interaction``, and the replay stopped on the unresolved reference."""
    receipt = _model(
        "Receipt",
        _relation("interaction", "world.scenes.fields.CompositeForeignKey", "interaction"),
    )
    src = _src(
        _model("Interaction"),
        receipt,
        _model("Scene"),
        # Interaction waits on Scene, which is created after Receipt, so nothing but the
        # composite key keeps Receipt from being created first.
        _fk("interaction", "scene", "scene"),
    )

    out, _stats = rewrite(src, check_only=False)

    order = _create_order(out)
    assert order.index("Interaction") < order.index("Receipt"), order


def test_an_unknown_relation_field_stops_the_regeneration():
    """Regression for #4881. A relation the tool did not know was ordered as if it were a
    plain column, and only the ten-minute replay showed it."""
    src = _src(
        _model("Target"),
        _model("Owner", _relation("target", "some.app.fields.BrandNewRelation", "target")),
    )

    with pytest.raises(Exception, match="BrandNewRelation"):
        rewrite(src, check_only=False)
