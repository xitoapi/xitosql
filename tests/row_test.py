from typing import List, Optional
from xitosql.connection import Reply
from xitosql.database import Row

def _make_row(columns: List[str], values) -> Row:
    reply = Reply()
    for name in columns:
        reply._add_column(name)
    row_values: List[Optional[bytes]] = [Optional[bytes](v) for v in values]
    reply.rows.append(row_values)
    return Row(reply, 0)

def _raises_duplicate(fn, column_name: str) -> bool:
    try:
        fn()
        return False
    except ValueError as e:
        msg = str(e)
        return column_name in msg and "AS" in msg and "positional" in msg

def _raises_key_error(fn) -> bool:
    try:
        fn()
        return False
    except KeyError:
        return True

def _raises_index_error(fn) -> bool:
    try:
        fn()
        return False
    except IndexError:
        return True

def _raises_value_error(fn, expected: str) -> bool:
    try:
        fn()
        return False
    except ValueError as e:
        return expected in str(e)

def _raises_type_error(fn) -> bool:
    try:
        fn()
        return False
    except TypeError:
        return True

def test_unique_and_positional():
    row = _make_row(
        ["i", "f", "s", "b", "t", "z"],
        [b"-5", b"1.25", "नेपाल".encode(), b"\x00\xff", b"1", None],
    )
    assert len(row) == 6
    cols = row.columns
    assert cols == ["i", "f", "s", "b", "t", "z"]
    cols.append("mutated")
    assert row.columns == ["i", "f", "s", "b", "t", "z"]

    assert row.get_int("i") == -5
    assert row.get_float("f") == 1.25
    assert row.get_str("s") == "नेपाल"
    assert row.get_bytes("b") == b"\x00\xff"
    assert row.get_bool("t")
    assert row.is_null("z") and not row.is_null("i")

    assert row.get_int(0) == -5
    assert row.get_float(1) == 1.25
    assert row.get_str(2) == "नेपाल"
    assert row.get_bytes(3) == b"\x00\xff"
    assert row.get_bool(4)
    assert row.is_null(5) and not row.is_null(0)

    assert _raises_value_error(lambda: row.get_int("z"), "z is NULL")
    assert _raises_value_error(lambda: row.get_bytes("z"), "z is NULL")
    assert _raises_value_error(lambda: row.get_int(5), "column 5 is NULL")
    assert _raises_value_error(lambda: row.get_str(5), "column 5 is NULL")
    assert _raises_value_error(lambda: row.get_float(5), "column 5 is NULL")
    assert _raises_value_error(lambda: row.get_bool(5), "column 5 is NULL")
    assert _raises_value_error(lambda: row.get_bytes(5), "column 5 is NULL")

def test_duplicate_columns():
    row = _make_row(
        ["id", "name", "id"],
        [b"1", b"alice", b"2"],
    )
    assert len(row) == 3
    assert row.columns == ["id", "name", "id"]
    assert row.get_str("name") == "alice"
    assert not row.is_null("name")

    assert _raises_duplicate(lambda: row.get_int("id"), "id")
    assert _raises_duplicate(lambda: row.get_str("id"), "id")
    assert _raises_duplicate(lambda: row.get_float("id"), "id")
    assert _raises_duplicate(lambda: row.get_bool("id"), "id")
    assert _raises_duplicate(lambda: row.get_bytes("id"), "id")
    assert _raises_duplicate(lambda: row.is_null("id"), "id")

    assert row.get_int(0) == 1
    assert row.get_str(1) == "alice"
    assert row.get_int(2) == 2

    triple = _make_row(["id", "id", "id"], [b"10", None, b"30"])
    assert _raises_duplicate(lambda: triple.get_int("id"), "id")
    assert _raises_duplicate(lambda: triple.is_null("id"), "id")
    assert triple.get_int(0) == 10
    assert triple.is_null(1)
    assert _raises_value_error(lambda: triple.get_int(1), "column 1 is NULL")
    assert triple.get_int(2) == 30

def test_missing_bounds_and_types():
    row = _make_row(["id", "id"], [b"1", b"2"])
    assert _raises_key_error(lambda: row.get_int("missing"))
    assert _raises_key_error(lambda: row.get_str("missing"))
    assert _raises_key_error(lambda: row.get_float("missing"))
    assert _raises_key_error(lambda: row.get_bool("missing"))
    assert _raises_key_error(lambda: row.get_bytes("missing"))
    assert _raises_key_error(lambda: row.is_null("missing"))

    for bad in (-2, -1, 2, 100):
        assert _raises_index_error(lambda: row.get_int(bad))
        assert _raises_index_error(lambda: row.get_str(bad))
        assert _raises_index_error(lambda: row.get_float(bad))
        assert _raises_index_error(lambda: row.get_bool(bad))
        assert _raises_index_error(lambda: row.get_bytes(bad))
        assert _raises_index_error(lambda: row.is_null(bad))

    assert _raises_type_error(lambda: row.get_int(True))
    assert _raises_type_error(lambda: row.get_int(1.5))

test_unique_and_positional()
test_duplicate_columns()
test_missing_bounds_and_types()
print("row_test ok")
