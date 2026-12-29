from typing import List, Optional
from xitosql.sql import bind, is_read

class Unsupported:
    x: int

    def __init__(self, x: int = 0):
        self.x = x

def rejected(sql: str, *args) -> bool:
    try:
        bind(sql, True, *args)
        return False
    except ValueError:
        return True

def rejected_type(sql: str, *args) -> bool:
    try:
        bind(sql, True, *args)
        return False
    except TypeError:
        return True

def test_values():
    assert bind("SELECT 1", True) == "SELECT 1"
    assert bind("? ? ?", True, 1, -2, "a") == "1 -2 'a'"
    assert bind("? ?", True, True, False) == "1 0"
    assert bind("?", True, None) == "NULL"
    assert bind("?", True, 0.1) == "0.1e0"
    assert bind("?", True, 1e-7) == "1e-07"
    assert bind("?", True, b"\x00'\xff") == "X'0027ff'"
    assert bind("IN (?)", True, [1, 2, 3]) == "IN (1,2,3)"
    assert bind("IN (?)", True, ["a", "b'"]) == "IN ('a','b''')"

def test_escaping():
    assert bind("?", True, "' OR 1=1 -- ") == "''' OR 1=1 -- '"
    assert bind("?", True, "\\' OR 1=1 -- ") == "'\\\\'' OR 1=1 -- '"
    # With NO_BACKSLASH_ESCAPES a backslash is an ordinary character.
    assert bind("?", False, "\\'") == "'\\'''"
    # A value that contains a placeholder is not filled in again.
    assert bind("? ?", True, "?", 1) == "'?' 1"

def test_placeholders_in_quotes_and_comments():
    assert bind("'?' ?", True, 1) == "'?' 1"
    assert bind("'it''s ?' ?", True, 1) == "'it''s ?' 1"
    assert bind("'\\'?' ?", True, 1) == "'\\'?' 1"
    assert bind("'\\' ?", False, 1) == "'\\' 1"
    assert bind('"?" `?` ?', True, 1) == '"?" `?` 1'
    assert bind("/* ? */ ? # ?\n ?", True, 1, 2) == "/* ? */ 1 # ?\n 2"
    assert bind("? -- ?\n + ?", True, 1, 2) == "1 -- ?\n + 2"
    assert bind("5--?", True, 1) == "5--1"

def test_mistakes():
    assert rejected("?")
    assert rejected("?", 1, 2)
    assert rejected("SELECT 1", 1)
    assert rejected("?", float("nan"))
    assert rejected("?", float("inf"))
    empty: list[int] = []
    assert rejected("IN (?)", empty)

def test_optional():
    opt_str: Optional[str] = "hello"
    opt_empty_str: Optional[str] = ""
    opt_escaped_str: Optional[str] = "it's \\' here"
    opt_str_none: Optional[str] = None
    assert bind("?", True, opt_str) == "'hello'"
    assert bind("?", True, opt_empty_str) == "''"
    assert bind("?", True, opt_escaped_str) == "'it''s \\\\'' here'"
    assert bind("?", False, opt_escaped_str) == "'it''s \\'' here'"
    assert bind("?", True, opt_str_none) == "NULL"

    opt_int: Optional[int] = -42
    opt_zero: Optional[int] = 0
    opt_int_none: Optional[int] = None
    assert bind("? ? ?", True, opt_int, opt_zero, opt_int_none) == "-42 0 NULL"

    opt_float: Optional[float] = 0.1
    opt_float_exp: Optional[float] = 1e-7
    opt_float_none: Optional[float] = None
    opt_nan: Optional[float] = float("nan")
    opt_inf: Optional[float] = float("inf")
    assert bind("? ? ?", True, opt_float, opt_float_exp, opt_float_none) == "0.1e0 1e-07 NULL"
    assert rejected("?", opt_nan)
    assert rejected("?", opt_inf)

    opt_true: Optional[bool] = True
    opt_false: Optional[bool] = False
    opt_bool_none: Optional[bool] = None
    assert bind("? ? ?", True, opt_true, opt_false, opt_bool_none) == "1 0 NULL"

    opt_bytes: Optional[bytes] = b"\x00'\xff"
    opt_bytes_empty: Optional[bytes] = b""
    opt_bytes_none: Optional[bytes] = None
    assert bind("? ? ?", True, opt_bytes, opt_bytes_empty, opt_bytes_none) == "X'0027ff' X'' NULL"

    opt_list: Optional[List[int]] = [1, 2, 3]
    opt_list_empty: Optional[List[int]] = []
    opt_list_none: Optional[List[int]] = None
    assert bind("IN (?)", True, opt_list) == "IN (1,2,3)"
    assert bind("?", True, opt_list_none) == "NULL"
    assert rejected("IN (?)", opt_list_empty)

    list_of_opt: List[Optional[str]] = ["a", None, "b'\\"]
    list_of_none: List[Optional[str]] = [None]
    assert bind("IN (?)", True, list_of_opt) == "IN ('a',NULL,'b''\\\\')"
    assert bind("IN (?)", False, list_of_opt) == "IN ('a',NULL,'b''\\')"
    assert bind("IN (?)", True, list_of_none) == "IN (NULL)"

    opt_list_of_opt: Optional[List[Optional[str]]] = ["x", None, "y'"]
    opt_list_of_opt_none: Optional[List[Optional[str]]] = None
    assert bind("IN (?)", True, opt_list_of_opt) == "IN ('x',NULL,'y''')"
    assert bind("?", True, opt_list_of_opt_none) == "NULL"

    opt_bad: Optional[Unsupported] = Unsupported(1)
    opt_bad_none: Optional[Unsupported] = None
    assert rejected_type("?", Unsupported(1))
    assert rejected_type("?", opt_bad)
    assert bind("?", True, opt_bad_none) == "NULL"

def test_is_read():
    assert is_read("  select 1")
    assert is_read("\nSELECT 1")
    assert not is_read("INSERT INTO t SELECT 1")
    assert not is_read("WITH x AS (SELECT 1) DELETE FROM t")
    assert not is_read("")

test_values()
test_escaping()
test_placeholders_in_quotes_and_comments()
test_mistakes()
test_optional()
test_is_read()
print("bind_test ok")
