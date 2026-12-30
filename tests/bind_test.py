from typing import List, Optional
from xitosql import Param, Params
from xitosql.mysql import bind as bind_params
from xitosql.sql import is_read, to_params

def bind(sql: str, backslashes: bool, *args) -> str:
    return bind_params(sql, backslashes, to_params(*args))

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

def test_params_empty_and_basic():
    empty = Params()
    assert len(empty) == 0
    assert not empty
    assert bind("SELECT 1", True, empty) == "SELECT 1"
    assert bind("SELECT 1", False, empty) == "SELECT 1"
    assert rejected("SELECT ?", empty)

    p = Params()
    p.add(1).add(-2)
    p.append("a")
    p.add(True)
    p.append(False)
    p.add(None)
    p.add(0.1)
    p.add(1e-7)
    p.add(b"\x00'\xff")
    p.add([1, 2, 3])
    p.add(["a", "b'"])
    assert len(p) == 11
    assert bool(p)
    assert bind("? ? ? ? ? ? ? ? ? IN (?) IN (?)", True, p) == (
        "1 -2 'a' 1 0 NULL 0.1e0 1e-07 X'0027ff' IN (1,2,3) IN ('a','b''')"
    )

    built = Params(1, "two", True, None, [4, 5])
    assert len(built) == 5
    assert bind("? ? ? ? IN (?)", True, built) == "1 'two' 1 NULL IN (4,5)"

    left = Params(1, "x")
    right = Params(True, None)
    left.extend(right)
    assert len(left) == 4
    assert len(right) == 2
    assert bind("? ? ? ?", True, left) == "1 'x' 1 NULL"
    assert bind("? ?", True, right) == "1 NULL"

    count = 0
    for item in left:
        assert isinstance(item, Param)
        count += 1
    assert count == 4
    assert bind("?", True, left[1]) == "'x'"
    assert bind("? ?", True, Param(42), "ok") == "42 'ok'"
    assert bind("IN (?)", True, [Param(1), Param("a'"), Param(None)]) == "IN (1,'a''',NULL)"

def test_params_escaping_and_reuse():
    opt_escaped: Optional[str] = "it's \\' here"
    list_of_opt: List[Optional[str]] = ["a", None, "b'\\"]
    p = Params()
    p.add("\\' OR 1=1 -- ")
    p.add(opt_escaped)
    p.add(list_of_opt)
    p.add("?")
    p.add(1)

    expected_bs = "'\\\\'' OR 1=1 -- ' 'it''s \\\\'' here' IN ('a',NULL,'b''\\\\') '?' 1"
    expected_no_bs = "'\\'' OR 1=1 -- ' 'it''s \\'' here' IN ('a',NULL,'b''\\') '?' 1"
    sql = "? ? IN (?) ? ?"
    assert bind(sql, True, p) == expected_bs
    assert bind(sql, False, p) == expected_no_bs
    assert bind(sql, True, p) == expected_bs
    assert len(p) == 5

def test_params_optional():
    opt_int: Optional[int] = -42
    opt_int_none: Optional[int] = None
    opt_str: Optional[str] = "hello"
    opt_str_none: Optional[str] = None
    opt_bool: Optional[bool] = False
    opt_bool_none: Optional[bool] = None
    opt_float: Optional[float] = 2.5
    opt_float_none: Optional[float] = None
    opt_bytes: Optional[bytes] = b"\x01\x02"
    opt_bytes_none: Optional[bytes] = None
    opt_list: Optional[List[int]] = [7, 8]
    opt_list_none: Optional[List[int]] = None
    opt_bad_none: Optional[Unsupported] = None

    p = Params()
    p.add(opt_int)
    p.add(opt_int_none)
    p.add(opt_str)
    p.add(opt_str_none)
    p.add(opt_bool)
    p.add(opt_bool_none)
    p.add(opt_float)
    p.add(opt_float_none)
    p.add(opt_bytes)
    p.add(opt_bytes_none)
    p.add(opt_list)
    p.add(opt_list_none)
    p.add(opt_bad_none)

    assert bind("? ? ? ? ? ? ? ? ? ? IN (?) ? ?", True, p) == (
        "-42 NULL 'hello' NULL 0 NULL 2.5e0 NULL X'0102' NULL IN (7,8) NULL NULL"
    )

def test_params_validation():
    assert rejected("? ?", Params(1))
    assert rejected("?", Params(1, 2))
    assert rejected("SELECT 1", Params(1))

    p_nan = Params()
    p_nan.add(float("nan"))
    assert rejected("?", p_nan)

    p_inf = Params()
    p_inf.add(float("inf"))
    assert rejected("?", p_inf)

    opt_nan: Optional[float] = float("nan")
    assert rejected("?", Params(opt_nan))
    assert rejected("IN (?)", Params([1.0, float("inf")]))

    empty_list: List[int] = []
    p_empty_list = Params()
    p_empty_list.add(empty_list)
    assert rejected("IN (?)", p_empty_list)

    opt_empty_list: Optional[List[int]] = []
    assert rejected("IN (?)", Params(opt_empty_list))

    try:
        Params().add(Unsupported(1))
        assert False
    except TypeError:
        pass

    opt_bad: Optional[Unsupported] = Unsupported(1)
    try:
        Params().add(opt_bad)
        assert False
    except TypeError:
        pass

    try:
        Param(Params())
        assert False
    except TypeError:
        pass

    try:
        Params().add(Params())
        assert False
    except TypeError:
        pass

    assert rejected_type("? ?", Params(1), 2)
    assert rejected_type("? ?", 1, Params(2))
    assert rejected_type("? ?", Params(1), Params(2))
    assert rejected_type("?", Params(), 1)
    assert rejected_type("SELECT 1", Params(), Params())

def build_where(author_id: Optional[int], published: Optional[bool], tags: Optional[List[str]]):
    clauses: List[str] = []
    params = Params()
    if author_id is not None:
        clauses.append("author_id = ?")
        params.add(author_id)
    if published is not None:
        clauses.append("published = ?")
        params.add(published)
    if tags is not None:
        clauses.append("tag IN (?)")
        params.add(tags)
    sql = "SELECT id FROM posts"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    return sql, params

def test_params_dynamic_where():
    sql0, p0 = build_where(None, None, None)
    assert bind(sql0, True, p0) == "SELECT id FROM posts"

    sql1, p1 = build_where(42, None, None)
    assert bind(sql1, True, p1) == "SELECT id FROM posts WHERE author_id = 42"

    sql3, p3 = build_where(7, True, ["news", "it's\\"])
    assert bind(sql3, True, p3) == (
        "SELECT id FROM posts WHERE author_id = 7 AND published = 1 AND tag IN ('news','it''s\\\\')"
    )
    assert bind(sql3, False, p3) == (
        "SELECT id FROM posts WHERE author_id = 7 AND published = 1 AND tag IN ('news','it''s\\')"
    )

test_values()
test_escaping()
test_placeholders_in_quotes_and_comments()
test_mistakes()
test_optional()
test_is_read()
test_params_empty_and_basic()
test_params_escaping_and_reuse()
test_params_optional()
test_params_validation()
test_params_dynamic_where()
print("bind_test ok")
