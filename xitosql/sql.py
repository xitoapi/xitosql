"""Puts values into SQL. MySQL's client library cannot run prepared statements
without blocking, so values are written into the statement as literals."""
import math

def _literal(value, backslashes: bool):
    if value is None:
        return "NULL"
    elif isinstance(value, bool):
        return "1" if value else "0"
    elif isinstance(value, int):
        return str(value)
    elif isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise ValueError("MySQL cannot store nan or inf")
        text = str(value)
        # Without an exponent MySQL would read a DECIMAL.
        return text if "e" in text else text + "e0"
    elif isinstance(value, str):
        text = value.replace("'", "''")
        return "'" + (text.replace("\\", "\\\\") if backslashes else text) + "'"
    elif isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    elif isinstance(value, list):
        if not value:
            raise ValueError("cannot use an empty list in a query")
        return ",".join([_literal(item, backslashes) for item in value])
    else:
        raise TypeError("cannot use this type in a query")

def _skip(sql: str, start: int, backslashes: bool) -> int:
    """Returns the end of the string, name or comment at `start`, or `start`."""
    char = sql[start]
    end = len(sql)
    if char == "'" or char == '"' or char == "`":
        i = start + 1
        while i < end and sql[i] != char:
            i += 2 if sql[i] == "\\" and backslashes and char != "`" else 1
        return min(i + 1, end)
    if sql[start:start + 2] == "/*":
        close = sql.find("*/", start + 2)
        return end if close < 0 else close + 2
    # MySQL needs a space or control character after `--`; `5--1` is arithmetic.
    dashes = sql[start:start + 2] == "--" and (start + 2 == end or sql[start + 2] <= " ")
    if char == "#" or dashes:
        close = sql.find("\n", start)
        return end if close < 0 else close
    return start

def bind(sql: str, backslashes: bool, *args) -> str:
    """Replaces each `?` outside strings, names and comments with a value."""
    literals = [_literal(arg, backslashes) for arg in args]
    parts: list[str] = []
    used = copied = i = 0
    while i < len(sql):
        if sql[i] == "?":
            if used < len(literals):
                parts.append(sql[copied:i])
                parts.append(literals[used])
            used += 1
            i += 1
            copied = i
        else:
            i = max(_skip(sql, i, backslashes), i + 1)
    if used != len(literals):
        raise ValueError(f"the query has {used} placeholders, but {len(literals)} values were given")
    parts.append(sql[copied:])
    return "".join(parts)

def is_read(sql: str) -> bool:
    return sql.lstrip()[:6].upper() == "SELECT"
