"""Generate the planted-bug eval tasks (task.yaml, hidden tests, reference.patch).

Run once after editing the definitions below: ``uv run python evals/build_planted.py``.
Then check them with ``patchpilot evals validate``.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import yaml

from patchpilot.tools import git

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks"

# id: (repo, split, issue, hidden test source, fail_to_pass names, [(file, old, new)])
DEFS: dict[str, dict] = {
    "textkit-truncate-width": dict(
        repo="textkit",
        split="dev",
        issue="""truncate() returns strings longer than the requested width

`truncate(text, width)` is documented to return at most `width` characters, but when the
text is cut the suffix is added on top:

```python
>>> from textkit import truncate
>>> truncate("abcdefghij", 6)
'abcdef...'   # 9 characters, expected 'abc...'
```
""",
        tests="""from textkit import truncate


def test_truncate_respects_width():
    assert truncate("abcdefghij", 6) == "abc..."
    assert len(truncate("x" * 50, 10)) == 10


def test_truncate_custom_suffix():
    assert truncate("hello world", 7, suffix="~") == "hello ~"
""",
        f2p=["test_truncate_respects_width", "test_truncate_custom_suffix"],
        fix=[
            (
                "textkit/strings.py",
                "return text[:width] + suffix",
                "return text[: max(0, width - len(suffix))] + suffix",
            )
        ],
    ),
    "textkit-slugify-separators": dict(
        repo="textkit",
        split="heldout",
        issue="""slugify produces repeated dashes

Punctuation next to spaces produces several separators in a row:

    slugify("Hello, World!")  ->  "hello--world"

The docstring says it should be "hello-world". Runs of separators should collapse into one.
""",
        tests="""from textkit import slugify


def test_slugify_collapses_separators():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("a -- b") == "a-b"
    assert slugify("x  y", sep="_") == "x_y"
""",
        f2p=["test_slugify_collapses_separators"],
        fix=[
            (
                "textkit/strings.py",
                'text = re.sub(r"[^a-zA-Z0-9]", sep, text.lower())',
                'text = re.sub(r"[^a-zA-Z0-9]+", sep, text.lower())',
            )
        ],
    ),
    "ledger-discount-percent": dict(
        repo="ledger",
        split="dev",
        issue="""Cart discount is subtracted as a flat amount instead of a percentage

```python
cart = Cart()
cart.add("book", 200.0)
cart.apply_discount(10)   # 10 percent
cart.total()              # 190.0, expected 180.0
```

`apply_discount` takes a percentage but `total()` subtracts the number directly.
""",
        tests="""from ledger import Cart


def test_discount_is_percentage():
    cart = Cart()
    cart.add("book", 200.0)
    cart.apply_discount(10)
    assert cart.total() == 180.0


def test_discount_then_tax():
    cart = Cart(tax_rate=0.5)
    cart.add("lamp", 40.0)
    cart.apply_discount(25)
    assert cart.total() == 45.0
""",
        f2p=["test_discount_is_percentage", "test_discount_then_tax"],
        fix=[
            (
                "ledger/cart.py",
                "discounted = self.subtotal() - self.discount_percent",
                "discounted = self.subtotal() * (1 - self.discount_percent / 100)",
            )
        ],
    ),
    "ledger-add-merges-quantity": dict(
        repo="ledger",
        split="dev",
        issue="""Adding the same item twice loses the first quantity

The docstring of `Cart.add` says adding an existing item increases its quantity, but:

```python
cart = Cart()
cart.add("pen", 1.5, 2)
cart.add("pen", 1.5, 3)
cart.items["pen"].quantity   # 3, expected 5
```
""",
        tests="""from ledger import Cart


def test_add_existing_item_increases_quantity():
    cart = Cart()
    cart.add("pen", 1.5, 2)
    cart.add("pen", 1.5, 3)
    assert cart.items["pen"].quantity == 5
    assert cart.total() == 7.5
""",
        f2p=["test_add_existing_item_increases_quantity"],
        fix=[
            (
                "ledger/cart.py",
                "        self.items[name] = LineItem(name, unit_price, quantity)",
                "        if name in self.items:\n            self.items[name].quantity += quantity\n"
                "        else:\n            self.items[name] = LineItem(name, unit_price, quantity)",
            )
        ],
    ),
    "ledger-round-half-up": dict(
        repo="ledger",
        split="heldout",
        issue="""round_money rounds some halves down

`round_money` is documented to round halves away from zero, but `round_money(2.675)`
returns `2.67` and `round_money(0.125)` returns `0.12`. Invoices are off by a cent.
Expected `2.68` and `0.13` (and `-0.13` for `-0.125`).
""",
        tests="""from ledger import round_money


def test_round_half_up():
    assert round_money(2.675) == 2.68
    assert round_money(0.125) == 0.13
    assert round_money(-0.125) == -0.13
    assert round_money(1.004) == 1.0
""",
        f2p=["test_round_half_up"],
        fix=[
            (
                "ledger/money.py",
                '''def round_money(amount: float) -> float:
    """Round to cents, halves away from zero (2.675 -> 2.68)."""
    return round(amount, 2)''',
                '''def round_money(amount: float) -> float:
    """Round to cents, halves away from zero (2.675 -> 2.68)."""
    from decimal import ROUND_HALF_UP, Decimal

    return float(Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))''',
            )
        ],
    ),
    "datespan-saturday-weekend": dict(
        repo="datespan",
        split="dev",
        issue="""Saturday is treated as a business day

`is_weekend(date(2024, 3, 9))` (a Saturday) returns False, so `next_business_day` of a
Friday returns the Saturday instead of the Monday.
""",
        tests="""from datetime import date

from datespan import is_weekend, next_business_day


def test_saturday_is_weekend():
    assert is_weekend(date(2024, 3, 9))


def test_friday_next_business_day_is_monday():
    assert next_business_day(date(2024, 3, 8)) == date(2024, 3, 11)
""",
        f2p=["test_saturday_is_weekend", "test_friday_next_business_day_is_monday"],
        fix=[("datespan/days.py", "return day.weekday() >= 6", "return day.weekday() >= 5")],
    ),
    "datespan-business-days-inclusive": dict(
        repo="datespan",
        split="heldout",
        issue="""business_days excludes the end date

The docstring says both ends are inclusive, but `business_days(date(2024, 3, 4), date(2024, 3, 4))`
(a Monday) returns 0 instead of 1, and Monday to Friday of one week returns 4 instead of 5.
""",
        tests="""from datetime import date

from datespan import business_days


def test_business_days_inclusive():
    assert business_days(date(2024, 3, 4), date(2024, 3, 4)) == 1
    assert business_days(date(2024, 3, 4), date(2024, 3, 8)) == 5
    assert business_days(date(2024, 3, 6), date(2024, 3, 8)) == 3


def test_business_days_reversed():
    assert business_days(date(2024, 3, 8), date(2024, 3, 4)) == 0
""",
        f2p=["test_business_days_inclusive"],
        fix=[("datespan/days.py", "    while day < end:", "    while day <= end:")],
    ),
    "datespan-minutes-parse": dict(
        repo="datespan",
        split="heldout",
        issue="""parse_duration gets minutes wrong

`parse_duration("1h30m")` returns 14400 but should be 5400. `parse_duration("2m")` returns
720 instead of 120. Hours and seconds look fine.
""",
        tests="""from datespan import format_duration, parse_duration


def test_parse_minutes():
    assert parse_duration("1h30m") == 5400
    assert parse_duration("2m") == 120


def test_roundtrip():
    for s in (59, 61, 3599, 3661, 7322):
        assert parse_duration(format_duration(s)) == s
""",
        f2p=["test_parse_minutes", "test_roundtrip"],
        fix=[("datespan/duration.py", '"m": 360', '"m": 60')],
    ),
    "minicache-get-refreshes": dict(
        repo="minicache",
        split="dev",
        issue="""LRUCache.get does not count as a use

The class docstring says `get` counts as a use, but a key that was just read is still
evicted first:

```python
c = LRUCache(2)
c.put("a", 1); c.put("b", 2)
c.get("a")
c.put("c", 3)
"a" in c   # False, expected True ("b" is least recently used)
```

(You may also notice eviction looks off; this report is only about `get`.)
""",
        tests="""from minicache import LRUCache


def test_get_refreshes_recency():
    c = LRUCache(3)
    for k in "abc":
        c.put(k, k)
    c.get("a")
    c.put("d", "d")
    c.put("e", "e")
    assert "a" in c
    assert "b" not in c
""",
        f2p=["test_get_refreshes_recency"],
        fix=[
            (
                "minicache/lru.py",
                "            return default\n        return self._data[key]",
                "            return default\n        self._data.move_to_end(key)\n        return self._data[key]",
            )
        ],
    ),
    "minicache-capacity-eviction": dict(
        repo="minicache",
        split="heldout",
        issue="""LRUCache holds one more item than its capacity

```python
c = LRUCache(2)
for k in "abc":
    c.put(k, k)
len(c)   # 3, expected 2
```
""",
        tests="""from minicache import LRUCache


def test_capacity_respected():
    c = LRUCache(2)
    for k in "abc":
        c.put(k, k)
    assert len(c) == 2
    assert "a" not in c and "b" in c and "c" in c
""",
        f2p=["test_capacity_respected"],
        fix=[
            (
                "minicache/lru.py",
                "if len(self._data) > self.capacity + 1:",
                "if len(self._data) > self.capacity:",
            )
        ],
    ),
    "csvlite-escaped-quotes": dict(
        repo="csvlite",
        split="heldout",
        issue='''parse_line drops escaped quotes

A doubled quote inside a quoted field should produce one quote character:

    parse_line('a,"say ""hi""",b')  ->  ['a', 'say hi', 'b']

Expected `['a', 'say "hi"', 'b']`.
''',
        tests='''from csvlite import parse_line


def test_doubled_quotes():
    assert parse_line('a,"say ""hi""",b') == ["a", 'say "hi"', "b"]
    assert parse_line('""""') == ['"']
''',
        f2p=["test_doubled_quotes"],
        fix=[
            (
                "csvlite/parse.py",
                """            if ch == '"':
                in_quotes = False""",
                """            if ch == '"' and i + 1 < len(line) and line[i + 1] == '"':
                buf.append('"')
                i += 1
            elif ch == '"':
                in_quotes = False""",
            )
        ],
    ),
    "csvlite-header-normalize": dict(
        repo="csvlite",
        split="heldout",
        issue="""read_records does not normalise header names

The docstring says header names are stripped and lowercased, but
`read_records("Name , AGE\\nann,3")` gives `[{'Name ': 'ann', ' AGE': '3'}]`
instead of `[{'name': 'ann', 'age': '3'}]`.
""",
        tests="""from csvlite import read_records


def test_header_normalised():
    assert read_records("Name , AGE\\nann,3") == [{"name": "ann", "age": "3"}]
""",
        f2p=["test_header_normalised"],
        fix=[
            (
                "csvlite/parse.py",
                "    header = parse_line(lines[0], delimiter)",
                "    header = [h.strip().lower() for h in parse_line(lines[0], delimiter)]",
            )
        ],
    ),
}

VISIBLE = {
    "textkit": ["tests/test_strings.py", "tests/test_wrap.py"],
    "ledger": ["tests/test_cart.py", "tests/test_money.py"],
    "datespan": ["tests/test_days.py", "tests/test_duration.py"],
    "minicache": ["tests/test_lru.py", "tests/test_ttl.py"],
    "csvlite": ["tests/test_parse.py"],
}


def reference_patch(repo: str, fix: list[tuple[str, str, str]]) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "ws"
        base = git.prepare_workspace(str(HERE / "repos" / repo), root)
        for rel, old, new in fix:
            p = root / rel
            text = p.read_text(encoding="utf-8")
            assert text.count(old) == 1, f"{rel}: {old!r} must match once"
            p.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
        return git.diff(root, base)


def _str_presenter(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


def main() -> None:
    yaml.SafeDumper.add_representer(str, _str_presenter)
    for task_id, d in DEFS.items():
        out = TASKS / task_id
        if out.exists():
            shutil.rmtree(out)
        (out / "hidden_tests").mkdir(parents=True)
        hidden_name = f"test_hidden_{task_id.replace('-', '_')}.py"
        (out / "hidden_tests" / hidden_name).write_text(d["tests"], encoding="utf-8", newline="\n")
        (out / "reference.patch").write_text(
            reference_patch(d["repo"], d["fix"]), encoding="utf-8", newline="\n"
        )
        task = {
            "id": task_id,
            "repo": f"../../repos/{d['repo']}",
            "base_commit": None,
            "split": d["split"],
            "issue": d["issue"],
            "setup": [],
            "test_command": "python -m pytest -q -p no:cacheprovider",
            "hidden_tests_dir": "tests",
            "fail_to_pass": [f"tests/{hidden_name}::{n}" for n in d["f2p"]],
            "pass_to_pass": VISIBLE[d["repo"]],
            "timeout_seconds": 300,
        }
        (out / "task.yaml").write_text(
            yaml.safe_dump(task, sort_keys=False, width=100), encoding="utf-8", newline="\n"
        )
        print("wrote", task_id)


if __name__ == "__main__":
    main()
