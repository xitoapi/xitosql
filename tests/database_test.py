import asyncio
import os
import time
from typing import List, Optional
from xito.loop import IOLoop
from xitosql import (ConnectionLost, Database, DeadlockException, LostConnectionException, MySQLError, MySQLTimeout,
                     Param, Params, QueryException, QueryTimeoutException, UniqueConstraintViolationException)

HOST = os.getenv("DB_HOST", default="127.0.0.1")

def database(pool_size: int = 4, port: str = "DB_PORT", password: str = "", connect_timeout: float = 5.0,
             query_timeout: float = 5.0):
    host = HOST if port == "DB_PORT" else "127.0.0.1"
    return Database(host=host, port=int(os.getenv(port, default="0")),
                    password=password if password else os.getenv("DB_PASSWORD", default=""),
                    database="xito_test", pool_size=pool_size, connect_timeout=connect_timeout,
                    query_timeout=query_timeout)

async def number(db, sql: str, *args):
    return (await db.fetch(sql, *args))[0].get_int("n")

async def test_values(db):
    rows = await db.fetch("SELECT ? i, ? f, ? s, ? b, ? t, ? z, CAST('1.50' AS DECIMAL(5,2)) d, "
                          "CAST('2026-01-31 09:00:00' AS DATETIME) at", -5, 0.1, "नेपाल 🎉", b"\x00\xff'", True, None)
    row = rows[0]
    assert row.get_int("i") == -5
    assert row.get_float("f") == 0.1
    assert row.get_str("s") == "नेपाल 🎉"
    assert row.get_bytes("b") == b"\x00\xff'"
    assert row.get_bool("t")
    assert row.is_null("z") and not row.is_null("i")
    assert row.get_str("d") == "1.50"
    assert row.get_str("at") == "2026-01-31 09:00:00"
    try:
        row.get_int("z")
        assert False
    except ValueError:
        pass
    try:
        row.get_int("missing")
        assert False
    except KeyError:
        pass
    assert len(await db.fetch("SELECT 1 n FROM DUAL WHERE 1 = 0")) == 0

async def test_injection(db):
    await db.execute("DELETE FROM items")
    hostile = ["' OR '1'='1", "\\' OR 1=1 -- ", "'; DROP TABLE items; -- ", "\\", "'", "''", "\\\\'", "a\x00b\n\r\x1a\"",
               "?", "%s", "/*", "¿'"]
    for text in hostile:
        await db.execute("INSERT INTO items (name) VALUES (?)", text)
        found = await db.fetch("SELECT name FROM items WHERE name = ? COLLATE utf8mb4_bin", text)
        assert [r.get_str("name") for r in found] == [text]
    assert (await number(db, "SELECT COUNT(*) n FROM items WHERE name IN (?)", hostile)) == len(hostile)
    try:
        await db.execute("DELETE FROM items; DELETE FROM items")
        assert False
    except MySQLError as e:
        assert e.code == 1064
    # The same with backslashes as ordinary characters.
    async with db.transaction() as tx:
        await tx.execute("SET @old = @@sql_mode, SESSION sql_mode = CONCAT(@@sql_mode, ',NO_BACKSLASH_ESCAPES')")
        for text in hostile:
            assert (await tx.fetch("SELECT ? s", text))[0].get_str("s") == text
        await tx.execute("SET SESSION sql_mode = @old")

async def test_results(db):
    await db.execute("TRUNCATE items")
    done = await db.execute("INSERT INTO items (name) VALUES (?), (?)", "a", "b")
    assert done.affected_rows == 2 and done.last_insert_id == 1
    # Only rows that change are counted.
    assert (await db.execute("UPDATE items SET name = ?", "a")).affected_rows == 1
    assert (await number(db, "CALL two_results()")) == 1
    assert (await number(db, "SELECT 3 n")) == 3

async def test_large(db):
    await db.execute("DELETE FROM items")
    for size in (8000, 9000, 70000, 5000000):
        text = "x'" * (size // 2)
        await db.execute("INSERT INTO items (body) VALUES (?)", text)
        rows = await db.fetch("SELECT body FROM items ORDER BY id DESC LIMIT 1")
        assert rows[0].get_str("body") == text
    rows = await db.fetch("SELECT a.n FROM digits a, digits b, digits c, digits d, digits e")
    assert len(rows) == 100000

async def test_errors_keep_the_connection():
    db = database(1)
    before = await number(db, "SELECT CONNECTION_ID() n")
    try:
        await db.fetch("SELECT * FROM missing")
        assert False
    except MySQLError as e:
        assert e.code == 1146 and "missing" in str(e)
    assert (await number(db, "SELECT CONNECTION_ID() n")) == before
    db.close()
    try:
        await db.fetch("SELECT 1 n")
        assert False
    except MySQLError as e:
        assert "closed" in str(e)

async def expect_unique(statement, sql: str):
    try:
        await statement
        assert False
    except UniqueConstraintViolationException as e:
        assert e.code == 1062 and e.dialect == "mysql" and e.sql == sql
        assert e.database_message.startswith("Duplicate entry")
        assert str(e) == f"{e.database_message} (Connection: mysql, SQL: {sql})"

async def test_unique_constraint(db):
    await db.execute("DELETE FROM items")
    await db.execute("INSERT INTO items (id, name) VALUES (?, ?)", 1, "first")
    insert = "INSERT INTO items (id, name) VALUES (?, ?)"
    await expect_unique(db.execute(insert, 1, "secret"), insert)
    async with db.transaction() as tx:
        await expect_unique(tx.execute(insert, 1, "secret"), insert)
        # Only the statement failed, so the transaction goes on.
        await tx.execute(insert, 2, "second")
        await tx.commit()
    assert (await number(db, "SELECT COUNT(*) n FROM items")) == 2
    try:
        await db.execute(insert, 1, "secret")
        assert False
    except QueryException as e:
        assert isinstance(e, UniqueConstraintViolationException)
        assert "secret" not in str(e)
        assert repr(e.values) == "[1, 'secret']", repr(e.values)

async def test_statement_in_errors(db):
    try:
        await db.fetch("SELECT * FROM missing WHERE a = ? AND b IN (?)", "secret", ["hidden", "too"])
        assert False
    except QueryException as e:
        assert str(e) == ("Table 'xito_test.missing' doesn't exist "
                          "(Connection: mysql, SQL: SELECT * FROM missing WHERE a = ? AND b IN (?))"), str(e)
        assert len(e.values) == 2
    async with db.transaction() as tx:
        await tx.commit()
        try:
            await tx.commit()
            assert False
        except QueryException as e:
            assert str(e) == "the transaction is not open (Connection: mysql, SQL: COMMIT)"
        try:
            await tx.execute("DELETE FROM items WHERE name = ?", "secret")
            assert False
        except QueryException as e:
            assert str(e) == "the transaction is not open (Connection: mysql, SQL: DELETE FROM items WHERE name = ?)"

async def test_transactions(db):
    await db.execute("DELETE FROM items")
    async with db.transaction() as tx:
        await tx.execute("INSERT INTO items (name) VALUES (?)", "kept")
        assert (await number(db, "SELECT COUNT(*) n FROM items")) == 0
        await tx.commit()
        try:
            await tx.execute("INSERT INTO items (name) VALUES (?)", "late")
            assert False
        except MySQLError as e:
            assert "not open" in str(e)
    async with db.transaction() as tx:
        await tx.execute("INSERT INTO items (name) VALUES (?)", "forgotten")
    try:
        async with db.transaction() as tx:
            await tx.execute("INSERT INTO items (name) VALUES (?)", "failed")
            raise ValueError("stop")
    except ValueError:
        pass
    assert [r.get_str("name") for r in (await db.fetch("SELECT name FROM items"))] == ["kept"]

async def lock_in_order(db, first: int, second: int):
    """Returns whether MySQL chose this transaction to end the deadlock."""
    async with db.transaction() as tx:
        await tx.execute("UPDATE digits SET m = m + 1 WHERE n = ?", first)
        await asyncio.sleep(0.1)
        try:
            await tx.execute("UPDATE digits SET m = m + 1 WHERE n = ?", second)
        except DeadlockException as e:
            assert e.code == 1213 and e.sql.startswith("UPDATE digits") and repr(e.values) == f"[{second}]"
            try:
                await tx.execute("INSERT INTO items (name) VALUES (?)", "outside")
                assert False
            except MySQLError as late:
                assert "not open" in str(late)
            return True
        await tx.commit()
    return False

async def test_deadlock(db):
    await db.execute("DELETE FROM items")
    a = asyncio.create_task(lock_in_order(db, 1, 2))
    b = asyncio.create_task(lock_in_order(db, 2, 1))
    assert (await a) != (await b)
    assert (await number(db, "SELECT COUNT(*) n FROM items")) == 0

async def expect_not_open(statement):
    try:
        await statement
        assert False
    except MySQLError as e:
        assert "not open" in str(e)

async def expect_clean_connection(db, observer, m: int):
    """The only connection of `db` must have undone its transaction, which had
    updated digit 1 from `m`, and must save what runs on it next."""
    await observer.execute("DELETE FROM items")
    await db.execute("INSERT INTO items (name) VALUES (?)", "next")
    assert (await number(observer, "SELECT COUNT(*) n FROM items")) == 1, "a confirmed write was not saved"
    async with db.transaction() as tx:
        await tx.commit()
    assert (await number(observer, "SELECT m n FROM digits WHERE n = 1")) == m, "an undone write was saved"

async def lock_timeout(db, caught: bool):
    async with db.transaction() as tx:
        await tx.execute("UPDATE digits SET m = m + 1 WHERE n = 1")
        try:
            await tx.execute("UPDATE digits SET m = m + 1 WHERE n = 2")
            assert False
        except MySQLError as e:
            assert e.code == 1205
            if not caught:
                raise
        await expect_not_open(tx.execute("UPDATE digits SET m = m + 1 WHERE n = 3"))
        await expect_not_open(tx.commit())
        await expect_not_open(tx.rollback())

async def test_lock_timeout(observer):
    db = database(1)
    await db.execute("SET innodb_lock_wait_timeout = 1")
    before = await number(observer, "SELECT m n FROM digits WHERE n = 1")
    for caught in (False, True):
        async with observer.transaction() as holder:
            await holder.execute("UPDATE digits SET m = m + 1 WHERE n = 2")
            try:
                await lock_timeout(db, caught)
                assert caught
            except MySQLError as e:
                assert e.code == 1205 and not caught
        await expect_clean_connection(db, observer, before)
    db.close()

async def update_and_wait(db, in_statement: bool):
    async with db.transaction() as tx:
        await tx.execute("UPDATE digits SET m = m + 1 WHERE n = 1")
        if in_statement:
            await tx.fetch("SELECT SLEEP(0.5)")
        else:
            await asyncio.sleep(0.5)
        await tx.commit()

async def test_cancelled_transaction(observer):
    db = database(1)
    before = await number(observer, "SELECT m n FROM digits WHERE n = 1")
    for in_statement in (False, True):
        task = asyncio.create_task(update_and_wait(db, in_statement))
        await asyncio.sleep(0.1)
        task.cancel()
        try:
            await task
            assert False
        except asyncio.CancelledError:
            pass
        await expect_clean_connection(db, observer, before)
    db.close()

async def slow_id(db, order: list[int], i: int):
    n = await number(db, "SELECT CONNECTION_ID() n FROM (SELECT SLEEP(0.02)) t")
    order.append(i)
    return n

async def test_pool():
    db = database(3)
    order: list[int] = []
    start = time.time()
    tasks = [asyncio.create_task(slow_id(db, order, i)) for i in range(30)]
    ids = {await t for t in tasks}
    assert len(ids) == 3
    # In parallel: one after another would take 0.6 seconds.
    assert time.time() - start < 0.55
    # Served in turn, give or take those that run together.
    assert max([abs(order[i] - i) for i in range(30)]) <= 3
    db.close()

async def hold(db, seconds: float):
    async with db.transaction() as tx:
        await asyncio.sleep(seconds)

async def test_pool_timeout():
    db = database(1, connect_timeout=0.2)
    holder = asyncio.create_task(hold(db, 0.5))
    await asyncio.sleep(0.1)
    start = time.time()
    try:
        await db.fetch("SELECT 1 n")
        assert False
    except QueryTimeoutException as e:
        assert "no free connection" in str(e) and e.sql == "SELECT 1 n"
    assert 0.15 < time.time() - start < 0.35
    await holder
    assert (await number(db, "SELECT 2 n")) == 2
    db.close()

async def test_query_timeout():
    db = database(1, query_timeout=0.3)
    # An earlier query must not shorten the time of a later one.
    assert (await number(db, "SELECT 1 n")) == 1
    await asyncio.sleep(0.2)
    assert (await number(db, "SELECT 1 n FROM (SELECT SLEEP(0.2)) t")) == 1
    start = time.time()
    try:
        await db.fetch("SELECT SLEEP(?)", 3)
        assert False
    except QueryTimeoutException as e:
        assert e.code == 0 and str(e).endswith("(Connection: mysql, SQL: SELECT SLEEP(?))"), str(e)
    assert 0.25 < time.time() - start < 0.6
    assert (await number(db, "SELECT 1 n")) == 1
    db.close()

async def test_connect_failures():
    silent = database(1, port="SILENT_PORT", connect_timeout=0.3)
    start = time.time()
    try:
        await silent.fetch("SELECT 1 n")
        assert False
    except MySQLTimeout:
        pass
    assert 0.25 < time.time() - start < 0.6
    closed = database(1, port="CLOSED_PORT", connect_timeout=0.3)
    try:
        await closed.fetch("SELECT 1 n")
        assert False
    except ConnectionLost as e:
        assert e.code == 2003
    assert time.time() - start < 1.2
    try:
        async with closed.transaction():
            assert False
    except LostConnectionException as e:
        assert e.code == 2003 and e.sql == "" and str(e).endswith(" (Connection: mysql)"), str(e)
    denied = database(1, password="wrong")
    start = time.time()
    for _ in range(3):
        try:
            await denied.fetch("SELECT 1 n")
            assert False
        except MySQLError as e:
            assert e.code == 1045
    assert time.time() - start < 1.0

async def kill_later(db, connection: int):
    await asyncio.sleep(0.2)
    await db.execute("KILL ?", connection)

async def test_lost_connections(db):
    victim = database(1)
    # While idle: nothing was sent yet, so a write is safe too.
    await db.execute("DELETE FROM items")
    await db.execute("KILL ?", await number(victim, "SELECT CONNECTION_ID() n"))
    await asyncio.sleep(0.1)
    assert (await victim.execute("INSERT INTO items (name) VALUES (?)", "once")).affected_rows == 1
    await db.execute("KILL ?", await number(victim, "SELECT CONNECTION_ID() n"))
    await asyncio.sleep(0.1)
    async with victim.transaction() as tx:
        await tx.execute("INSERT INTO items (name) VALUES (?)", "twice")
        await tx.commit()
    assert (await number(db, "SELECT COUNT(*) n FROM items")) == 2
    # During a read: runs again.
    old = await number(victim, "SELECT CONNECTION_ID() n")
    killer = asyncio.create_task(kill_later(db, old))
    assert (await number(victim, "SELECT CONNECTION_ID() n FROM (SELECT SLEEP(0.5)) t")) != old
    await killer
    # During a write: nobody can tell whether it ran, so it is an error.
    killer = asyncio.create_task(kill_later(db, await number(victim, "SELECT CONNECTION_ID() n")))
    try:
        await victim.execute("INSERT INTO items (name) SELECT 'x' FROM (SELECT SLEEP(0.5)) t")
        assert False
    except LostConnectionException as e:
        assert e.code == 2013 and e.sql.startswith("INSERT INTO items"), str(e)
    await killer
    # In a transaction: a new connection would not have its earlier statements.
    try:
        async with victim.transaction() as tx:
            killer = asyncio.create_task(kill_later(db, (await tx.fetch("SELECT CONNECTION_ID() n"))[0].get_int("n")))
            await tx.fetch("SELECT SLEEP(0.5)")
            assert False
    except ConnectionLost:
        pass
    await killer
    assert (await number(victim, "SELECT 7 n")) == 7
    victim.close()

async def test_cut_results():
    # Never fewer rows: either all of them or an error.
    many = "SELECT a.n FROM digits a, digits b, digits c, digits d"
    for _ in range(10):
        db = database(1, port="CUTTING_PORT")
        assert len(await db.fetch(many)) == 10000
        db.close()
        db = database(1, port="CUTTING_PORT")
        try:
            async with db.transaction() as tx:
                await tx.fetch(many)
                assert False
        except ConnectionLost:
            pass
        assert len(await db.fetch(many)) == 10000
        db.close()

async def test_cancelled():
    db = database(1)
    for query in ("SELECT SLEEP(2) n", "SELECT 1 n"):
        holder = asyncio.create_task(hold(db, 0.1)) if query == "SELECT 1 n" else asyncio.create_task(hold(db, 0.0))
        await asyncio.sleep(0.05)
        task = asyncio.create_task(number(db, query))
        await asyncio.sleep(0.02)
        task.cancel()
        try:
            await task
            assert False
        except asyncio.CancelledError:
            pass
        await holder
        assert (await number(db, "SELECT 4 n")) == 4
    db.close()

async def test_one_query_at_a_time(db):
    async with db.transaction() as tx:
        slow = asyncio.create_task(tx.fetch("SELECT SLEEP(0.1) n"))
        await asyncio.sleep(0.03)
        try:
            await tx.fetch("SELECT 1 n")
            assert False
        except RuntimeError as e:
            assert "in use" in str(e)
        assert len(await slow) == 1
        assert (await tx.fetch("SELECT 5 n"))[0].get_int("n") == 5

def _percent_encode(text: str) -> str:
    hex_digits = "0123456789ABCDEF"
    out: list[str] = []
    for b in text.encode():
        code = int(b)
        if ((65 <= code <= 90) or (97 <= code <= 122) or (48 <= code <= 57)
                or code in (45, 46, 95, 126)):
            out.append(chr(code))
        else:
            out.append("%" + hex_digits[code >> 4] + hex_digits[code & 15])
    return "".join(out)

async def test_url_connections():
    port = int(os.getenv("DB_PORT", default="3306"))
    password = os.getenv("DB_PASSWORD", default="")
    encoded_pw = _percent_encode(password)
    url = f"mysql://root:{encoded_pw}@{HOST}:{port}/xito_test?pool_size=2&connect_timeout=5.0&query_timeout=5.0"

    db_direct = Database(url)
    assert (await number(db_direct, "SELECT 11 n")) == 11
    assert (await db_direct.fetch("SELECT DATABASE() d"))[0].get_str("d") == "xito_test"
    db_direct.close()

    db_from_url = Database.from_url(url)
    assert (await number(db_from_url, "SELECT 22 n")) == 22
    db_from_url.close()

    driver_url = f"mysql+libmysqlclient://root:{encoded_pw}@{HOST}:{port}/xito_test?pool_size=2"
    db_driver = Database.from_url(driver_url)
    assert (await number(db_driver, "SELECT 33 n")) == 33
    db_driver.close()

    wrong_port_url = f"mysql://root:{encoded_pw}@{HOST}:1/wrong_db?pool_size=1"
    db_override = Database(wrong_port_url, port=port, database="xito_test", pool_size=2)
    assert (await number(db_override, "SELECT 44 n")) == 44
    assert (await db_override.fetch("SELECT DATABASE() d"))[0].get_str("d") == "xito_test"
    db_override.close()

async def test_optional_params(db):
    opt_int: Optional[int] = -7
    opt_float: Optional[float] = 2.5
    opt_str: Optional[str] = "it's \\ नेपाल 🎉"
    opt_empty_str: Optional[str] = ""
    opt_bytes: Optional[bytes] = b"\x00\xff'"
    opt_bool: Optional[bool] = True
    none_int: Optional[int] = None
    none_str: Optional[str] = None
    none_bytes: Optional[bytes] = None

    rows = await db.fetch(
        "SELECT ? i, ? f, ? s, ? e, ? b, ? t, ? ni, ? ns, ? nb",
        opt_int, opt_float, opt_str, opt_empty_str, opt_bytes, opt_bool,
        none_int, none_str, none_bytes,
    )
    row = rows[0]
    assert row.get_int("i") == -7
    assert row.get_float("f") == 2.5
    assert row.get_str("s") == "it's \\ नेपाल 🎉"
    assert row.get_str("e") == ""
    assert row.get_bytes("b") == b"\x00\xff'"
    assert row.get_bool("t")
    assert row.is_null("ni") and row.is_null("ns") and row.is_null("nb")

    await db.execute("TRUNCATE items")
    first_name: Optional[str] = "alpha'\\"
    first_body: Optional[str] = None
    second_name: Optional[str] = None
    second_body: Optional[str] = "beta"
    r1 = await db.execute("INSERT INTO items (name, body) VALUES (?, ?)", first_name, first_body)
    r2 = await db.execute("INSERT INTO items (name, body) VALUES (?, ?)", second_name, second_body)
    assert r1.affected_rows == 1 and r2.affected_rows == 1

    found = await db.fetch("SELECT id, name, body FROM items WHERE name = ? COLLATE utf8mb4_bin", first_name)
    assert len(found) == 1
    assert found[0].get_str("name") == "alpha'\\"
    assert found[0].is_null("body")

    opt_ids: Optional[List[int]] = [r1.last_insert_id, r2.last_insert_id]
    assert (await number(db, "SELECT COUNT(*) n FROM items WHERE id IN (?)", opt_ids)) == 2

    async with db.transaction() as tx:
        await tx.execute("SET @old = @@sql_mode, SESSION sql_mode = CONCAT(@@sql_mode, ',NO_BACKSLASH_ESCAPES')")
        assert (await tx.fetch("SELECT ? s", first_name))[0].get_str("s") == "alpha'\\"
        await tx.execute("SET SESSION sql_mode = @old")
        await tx.execute("INSERT INTO items (name, body) VALUES (?, ?)", second_body, first_body)
        await tx.commit()

    assert (await number(db, "SELECT COUNT(*) n FROM items")) == 3

async def test_duplicate_columns_and_positional_access(db):
    rows = await db.fetch("SELECT 1 AS id, 2 AS id")
    assert len(rows) == 1
    row = rows[0]
    assert len(row) == 2
    assert row.columns == ["id", "id"]
    assert row.get_int(0) == 1
    assert row.get_int(1) == 2
    assert row.get_str(0) == "1"
    assert row.get_str(1) == "2"

    for getter in (
        lambda: row.get_int("id"),
        lambda: row.get_str("id"),
        lambda: row.get_float("id"),
        lambda: row.get_bool("id"),
        lambda: row.get_bytes("id"),
        lambda: row.is_null("id"),
    ):
        try:
            getter()
            assert False
        except ValueError as e:
            msg = str(e)
            assert "id" in msg and "AS" in msg and "positional" in msg

    try:
        row.get_int("missing")
        assert False
    except KeyError:
        pass

    for bad_index in (-1, 2):
        try:
            row.get_int(bad_index)
            assert False
        except IndexError:
            pass

    mixed = (await db.fetch("SELECT 1 AS id, 'alice' AS name, 2 AS id"))[0]
    assert mixed.get_str("name") == "alice"
    assert mixed.get_int(0) == 1
    assert mixed.get_str(1) == "alice"
    assert mixed.get_int(2) == 2
    try:
        mixed.get_int("id")
        assert False
    except ValueError as e:
        assert "id" in str(e)

    typed = (await db.fetch(
        "SELECT ? i, ? f, ? s, ? b, ? t, ? z",
        -9, 3.5, "hello", b"\x00\xab", True, None,
    ))[0]
    assert len(typed) == 6
    assert typed.get_int(0) == -9
    assert typed.get_float(1) == 3.5
    assert typed.get_str(2) == "hello"
    assert typed.get_bytes(3) == b"\x00\xab"
    assert typed.get_bool(4)
    assert typed.is_null(5) and not typed.is_null(0)
    try:
        typed.get_int(5)
        assert False
    except ValueError as e:
        assert "column 5 is NULL" in str(e)

    await db.execute("DROP TABLE IF EXISTS join_books, join_authors")
    await db.execute("CREATE TABLE join_authors (id INT PRIMARY KEY, name VARCHAR(50))")
    await db.execute("CREATE TABLE join_books (id INT PRIMARY KEY, author_id INT, name VARCHAR(50), pages INT)")
    await db.execute("INSERT INTO join_authors (id, name) VALUES (1, 'Ada'), (2, 'Grace')")
    await db.execute("INSERT INTO join_books (id, author_id, name, pages) VALUES (10, 1, 'Notes', 42)")

    joined = await db.fetch(
        "SELECT a.id, a.name, b.id, b.name, b.pages "
        "FROM join_authors a LEFT JOIN join_books b ON b.author_id = a.id "
        "ORDER BY a.id"
    )
    assert len(joined) == 2

    first = joined[0]
    assert first.columns == ["id", "name", "id", "name", "pages"]
    assert first.get_int("pages") == 42
    assert first.get_int(0) == 1
    assert first.get_str(1) == "Ada"
    assert first.get_int(2) == 10
    assert first.get_str(3) == "Notes"
    assert first.get_int(4) == 42
    try:
        first.get_int("id")
        assert False
    except ValueError as e:
        assert "id" in str(e)
    try:
        first.get_str("name")
        assert False
    except ValueError as e:
        assert "name" in str(e)

    second = joined[1]
    assert second.get_int(0) == 2
    assert second.get_str(1) == "Grace"
    assert second.is_null(2)
    assert second.is_null(3)
    assert second.is_null("pages")
    try:
        second.is_null("id")
        assert False
    except ValueError as e:
        assert "id" in str(e)
    try:
        second.get_int(2)
        assert False
    except ValueError as e:
        assert "column 2 is NULL" in str(e)

    await db.execute("DROP TABLE IF EXISTS join_books, join_authors")

async def query_posts(runner, author_id: Optional[int], published: Optional[bool],
                      tags: Optional[List[str]], title: Optional[str], min_score: Optional[float]):
    clauses: List[str] = []
    params = Params()
    if author_id is not None:
        clauses.append("author_id = ?")
        params.add(author_id)
    if published is not None:
        clauses.append("published = ?")
        params.append(published)
    if tags is not None:
        clauses.append("tag IN (?)")
        params.add(tags)
    if title is not None:
        clauses.append("title = ? COLLATE utf8mb4_bin")
        params.add(title)
    if min_score is not None:
        clauses.append("score >= ?")
        params.add(min_score)
    sql = "SELECT id, title, tag, payload FROM posts"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY id"
    return await runner.fetch(sql, params)

async def test_dynamic_params(db):
    await db.execute("DROP TABLE IF EXISTS posts")
    await db.execute(
        "CREATE TABLE posts ("
        "id INT AUTO_INCREMENT PRIMARY KEY, "
        "author_id INT NOT NULL, "
        "title VARCHAR(100) NOT NULL, "
        "published TINYINT(1) NOT NULL, "
        "tag VARCHAR(50), "
        "score DOUBLE, "
        "payload VARBINARY(32))"
    )

    none_tag: Optional[str] = None
    some_tag: Optional[str] = "news'\\"
    insert_sql = "INSERT INTO posts (author_id, title, published, tag, score, payload) VALUES (?, ?, ?, ?, ?, ?)"

    r1 = await db.execute(insert_sql, Params(1, "hello'\\", True, some_tag, 9.5, b"\x00\xff'"))
    r2 = await db.execute(insert_sql, Params(1, "draft", False, none_tag, 3.0, b"\x01"))
    assert r1.affected_rows == 1 and r2.affected_rows == 1

    async with db.transaction() as tx:
        r3 = await tx.execute(insert_sql, Params(2, "नेपाल 🎉", True, "tech", 7.25, b"\x02\x03"))
        assert r3.affected_rows == 1
        in_tx = await query_posts(tx, 2, True, ["tech", "news'\\"], None, 5.0)
        assert [r.get_str("title") for r in in_tx] == ["नेपाल 🎉"]
        await tx.commit()

    all_rows = await query_posts(db, None, None, None, None, None)
    assert len(all_rows) == 3
    assert all_rows[0].get_bytes("payload") == b"\x00\xff'"
    assert all_rows[1].is_null("tag")

    by_author = await query_posts(db, 1, None, None, None, None)
    assert [r.get_str("title") for r in by_author] == ["hello'\\", "draft"]

    multi = await query_posts(db, 1, True, ["news'\\", "tech"], "hello'\\", 9.0)
    assert [r.get_str("title") for r in multi] == ["hello'\\"]

    empty_match = await query_posts(db, 1, True, ["tech"], None, None)
    assert len(empty_match) == 0

    update_params = Params(10.0, 1, True, ["news'\\"])
    updated = await db.execute("UPDATE posts SET score = ? WHERE author_id = ? AND published = ? AND tag IN (?)",
                               update_params)
    assert updated.affected_rows == 1

    async with db.transaction() as tx:
        reusable = Params("\\' OR 1=1 -- ", "it's\\")
        row_default = (await tx.fetch("SELECT ? a, ? b", reusable))[0]
        assert row_default.get_str("a") == "\\' OR 1=1 -- "
        assert row_default.get_str("b") == "it's\\"

        await tx.execute("SET @old = @@sql_mode, SESSION sql_mode = CONCAT(@@sql_mode, ',NO_BACKSLASH_ESCAPES')")
        row_no_bs = (await tx.fetch("SELECT ? a, ? b", reusable))[0]
        assert row_no_bs.get_str("a") == "\\' OR 1=1 -- "
        assert row_no_bs.get_str("b") == "it's\\"
        await tx.execute("SET SESSION sql_mode = @old")

        row_again = (await tx.fetch("SELECT ? a, ? b", reusable))[0]
        assert row_again.get_str("a") == "\\' OR 1=1 -- "
        assert len(reusable) == 2

        tx_upd = await tx.execute("UPDATE posts SET published = ? WHERE author_id = ? AND tag IS NULL",
                                  Params(True, 1))
        assert tx_upd.affected_rows == 1
        await tx.rollback()

    still_draft = await query_posts(db, 1, False, None, None, None)
    assert [r.get_str("title") for r in still_draft] == ["draft"]

    try:
        await db.fetch("SELECT ? ?", Params(1), 2)
        assert False
    except TypeError:
        pass

    try:
        await db.fetch("SELECT ?", Params())
        assert False
    except ValueError:
        pass

    victim = database(1)
    old = await number(victim, "SELECT CONNECTION_ID() n")
    killer = asyncio.create_task(kill_later(db, old))
    retry_params = Params(1, "retry'\\")
    retried = await victim.fetch(
        "SELECT CONNECTION_ID() n, ? a, ? s FROM (SELECT SLEEP(0.5)) t",
        retry_params,
    )
    await killer
    assert retried[0].get_int("n") != old
    assert retried[0].get_int("a") == 1
    assert retried[0].get_str("s") == "retry'\\"
    assert len(retry_params) == 2
    victim.close()

    await db.execute("DROP TABLE posts")

async def main():
    db = database()
    await db.execute("DROP TABLE IF EXISTS items, digits")
    await db.execute("DROP PROCEDURE IF EXISTS two_results")
    await db.execute("CREATE TABLE items (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100), body LONGTEXT)")
    await db.execute("CREATE TABLE digits (n INT PRIMARY KEY, m INT NOT NULL DEFAULT 0)")
    await db.execute("INSERT INTO digits (n) VALUES (0),(1),(2),(3),(4),(5),(6),(7),(8),(9)")
    await db.execute("CREATE PROCEDURE two_results() BEGIN SELECT 1 n; SELECT 2 n; END")
    await test_values(db)
    await test_optional_params(db)
    await test_duplicate_columns_and_positional_access(db)
    await test_dynamic_params(db)
    await test_injection(db)
    await test_results(db)
    await test_large(db)
    await test_errors_keep_the_connection()
    await test_unique_constraint(db)
    await test_statement_in_errors(db)
    await test_transactions(db)
    await test_deadlock(db)
    await test_lock_timeout(db)
    await test_cancelled_transaction(db)
    await test_pool()
    await test_pool_timeout()
    await test_query_timeout()
    await test_connect_failures()
    await test_lost_connections(db)
    await test_cut_results()
    await test_cancelled()
    await test_one_query_at_a_time(db)
    await test_url_connections()
    db.close()
    print("database_test ok")

IOLoop().run(main())
