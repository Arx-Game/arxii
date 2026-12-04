"""Inside a genuine FK cycle only the back edges of a good member order are deferred,
not every edge (ADR-0276). A 3-cycle needs one deferred FK, not three."""

from __future__ import annotations

import ast

from optimize_initial_migration import order_within_cycle, rewrite
import pytest

HEADER = (
    "from django.db import migrations, models\n\n\n"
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


def _deferred_fields(source: str) -> set[tuple[str, str]]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        is_add = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        if is_add and node.func.attr == "AddField":
            kwargs = {kw.arg: kw.value for kw in node.keywords}
            found.add((ast.literal_eval(kwargs["model_name"]), ast.literal_eval(kwargs["name"])))
    return found


def test_three_cycle_defers_exactly_one_edge():
    src = _src(
        _model("A"),
        _model("B"),
        _model("C"),
        _fk("a", "b", "b"),
        _fk("b", "c", "c"),
        _fk("c", "a", "a"),
    )
    out, stats = rewrite(src, check_only=False)
    assert stats["deferred_addfield_cycle"] == 1
    assert stats["inlined_total"] == 2
    assert len(_deferred_fields(out)) == 1


def test_two_cycle_defers_exactly_one_edge():
    src = _src(_model("A"), _model("B"), _fk("a", "b", "b"), _fk("b", "a", "a"))
    _out, stats = rewrite(src, check_only=False)
    assert stats["deferred_addfield_cycle"] == 1


def test_inlined_cycle_edges_point_at_models_created_earlier():
    # Every inlined FK inside the cycle must target a model that precedes its owner.
    src = _src(
        _model("A"),
        _model("B"),
        _model("C"),
        _model("D"),
        _fk("a", "b", "b"),
        _fk("b", "c", "c"),
        _fk("c", "a", "a"),
        _fk("c", "d", "d"),
        _fk("d", "b", "b"),
    )
    out, stats = rewrite(src, check_only=False)
    order = _create_order(out)
    deferred = _deferred_fields(out)
    edges = {("a", "b"), ("b", "c"), ("c", "a"), ("c", "d"), ("d", "b")}
    for owner, target in edges:
        if (owner, owner_field(owner, target)) in deferred:
            continue
        assert order.index(target.upper()) < order.index(owner.upper()), (owner, target)
    assert stats["deferred_addfield_cycle"] <= 2


def owner_field(owner: str, target: str) -> str:
    return target  # fields are named after their target in these fixtures


def test_order_within_cycle_prefers_sources_first_and_sinks_last():
    # "before" edges: a must precede b, b must precede c; c -> a is the one back edge.
    members = ["a", "b", "c"]
    before = {("a", "b"), ("b", "c"), ("c", "a")}
    order = order_within_cycle(members, before)
    assert set(order) == set(members)
    back = [(u, v) for (u, v) in before if order.index(u) > order.index(v)]
    assert len(back) == 1


def test_cycle_free_input_is_unchanged():
    src = _src(_model("A"), _model("B"), _fk("b", "a", "a"))
    _out, stats = rewrite(src, check_only=False)
    assert stats["deferred_addfield_cycle"] == 0
    assert stats["sccs_non_trivial"] == 0


# Relations a model holds without a ForeignKey, OneToOneField or ManyToManyField. Django
# renders a model state only when every relation's target and every base is in it.


def test_a_composite_foreign_key_owner_is_created_after_its_target():
    """Regression for #4881. ``world.scenes.fields.CompositeForeignKey`` (#3979) is an
    ORM-only relation onto the partitioned ``Interaction`` table. Generation 3's first
    attempt created ``InteractionReadReceipt`` 27 chunks before ``Interaction``, and the
    replay stopped on the unresolved reference."""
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

    with pytest.raises(AssertionError, match="BrandNewRelation"):
        rewrite(src, check_only=False)


def test_a_proxy_model_is_created_after_its_base():
    """Regression for #4881. A proxy has no field that points at its parent, so ``bases``
    is its only tie to it. Generation 2 held no such model. Generation 3's second attempt
    created ``ArmorTemplate`` one chunk before ``ItemTemplate``, and the replay stopped
    with "Cannot resolve bases"."""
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
