# Runs on CPython and compiled by Codon. Needs no database.
from runner import bind, is_read

def rejected(sql: str, *args) -> bool:
    try:
        bind(sql, True, *args)
        return False
    except ValueError:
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
test_is_read()
print("bind_test ok")
