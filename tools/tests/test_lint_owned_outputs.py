"""The owned-outputs linter flags a new writer of an output outside its owner, honours a
reasoned suppression, and ratchets grandfathered counts down (#4599 follow-on)."""

from pathlib import Path

from lint_owned_outputs import check_source, ratchet_failures, registry_failures, scan
from owned_outputs import CallRule, FieldWriteRule, ManagerRule, OwnedOutput

COIN = OwnedOutput(
    name="Coin",
    owners=("bank.services.pay",),
    why="test",
    allowed=("bank/services.py",),
    calls=(CallRule(("mint_coin",)), CallRule(("credit",), attribute_only=True)),
    managers=(ManagerRule("CoinLedger", ("create",)),),
    field_writes=(FieldWriteRule(("balance",), ("Purse",), receiver_names=r"purse"),),
    instance_deletes=(("Purse",),),
    constructors=("CoinResult",),
    check_roll_sites=("dice/roller.py",),
    grandfathered={"old/legacy.py": 1},
)


def _lines(source: str, rel: str = "game/award.py") -> list[int]:
    return [f.line for f in check_source(source, rel, (COIN,))]


def test_each_kind_of_guarded_writer_is_flagged():
    source = (
        "mint_coin(1)\n"  # 1 bare call
        "bank.mint_coin(1)\n"  # 2 attribute call
        "row.credit(5)\n"  # 3 method call
        "CoinLedger.objects.create(amount=5)\n"  # 4 manager call
        "my_purse.balance += 5\n"  # 5 write, by receiver name
        "setattr(purse, 'balance', 0)\n"  # 6 setattr
        "Purse.objects.filter(pk=1).update(balance=0)\n"  # 7 queryset update
        "CoinResult(total=3)\n"  # 8 hand-built result
    )
    assert _lines(source) == [1, 2, 3, 4, 5, 6, 7, 8]


def test_bare_call_of_an_attribute_only_name_passes():
    assert _lines("credit(account, 5)\n") == []


def test_typed_receivers_are_found_by_annotation_assignment_and_loop():
    source = (
        "def a(p: Purse):\n"
        "    p.balance = 0\n"
        "def b():\n"
        "    p, _ = Purse.objects.get_or_create(pk=1)\n"
        "    p.balance -= 1\n"
        "    p.delete()\n"
        "def c():\n"
        "    for p in Purse.objects.all():\n"
        "        p.balance = 2\n"
        "def d(p):\n"
        "    p.balance = 3\n"  # untyped and unhinted: not flagged
    )
    assert _lines(source) == [2, 5, 6, 9]


def test_a_type_in_one_function_does_not_leak_into_another():
    source = "def a():\n    p = Purse.objects.get()\ndef b(p):\n    p.delete()\n"
    assert _lines(source) == []


def test_other_writes_pass():
    source = "wallet.balance = 0\nthing.delete()\nOther.objects.create()\nrandom.randint(1, 6)\n"
    assert _lines(source) == []


def test_random_counts_only_in_a_listed_check_roll_site():
    source = "import random\nfrom secrets import randbelow\nrandom.randint(1, 6)\nrandbelow(6)\n"
    assert _lines(source, "dice/roller.py") == [3, 4]
    assert _lines(source, "world/weather.py") == []


def test_a_reasoned_suppression_passes_and_a_bare_one_does_not():
    reasoned = "mint_coin(1)  # noqa: OWNED_OUTPUT staff refund, priced by the ticket\n"
    bare = "mint_coin(1)  # noqa: OWNED_OUTPUT\n"
    assert _lines(reasoned) == []
    assert _lines(bare) == [1]


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def test_allowed_modules_tests_and_migrations_are_not_scanned(tmp_path: Path):
    src = _tree(
        tmp_path,
        {
            "bank/services.py": "mint_coin(1)\n",
            "bank/tests/test_x.py": "mint_coin(1)\n",
            "bank/migrations/0001.py": "mint_coin(1)\n",
            "game/award.py": "mint_coin(1)\n",
        },
    )
    assert [f.path for f in scan(src, (COIN,))] == ["game/award.py"]


def test_the_ratchet_blocks_a_new_hit_and_a_stale_count(tmp_path: Path):
    grown = scan(_tree(tmp_path / "a", {"old/legacy.py": "mint_coin(1)\nmint_coin(2)\n"}), (COIN,))
    assert "baseline allows 1" in ratchet_failures(grown, (COIN,))[0]
    fixed = scan(_tree(tmp_path / "b", {"old/legacy.py": "pay()\n"}), (COIN,))
    assert "below its grandfathered count" in ratchet_failures(fixed, (COIN,))[0]
    same = scan(_tree(tmp_path / "c", {"old/legacy.py": "mint_coin(1)\n"}), (COIN,))
    assert ratchet_failures(same, (COIN,)) == []


def test_registry_names_real_owners_and_paths():
    """The shipped registry points at functions and modules that exist on this branch."""
    assert registry_failures() == []
