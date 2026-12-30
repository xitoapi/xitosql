"""Runs the shared code on a driver that is not MySQL, to show that it does not
depend on MySQL's syntax, errors or generated keys."""
from typing import List, Optional
from xito.loop import IOLoop
from xitosql import (ConnectionLost, Database, DeadlockException, Field, LostConnectionException, Model, MySQLError,
                     MySQLTimeout, Param, QueryException, QueryTimeoutException, UniqueConstraintViolationException)
from xitosql.connection import Connection, Driver, Reply
from xitosql.mysql import MySQL, MySQLConnection, _error
from xitosql.url import DatabaseConfig

class Note(Model):
    id: int = Field(primary_key=True)
    text: str | None

class FakeConnection(Connection):
    _log: List[str]
    _losses: List[int]
    _failing: List[str]
    _failure: int

    def __init__(self, log: List[str], losses: List[int], failing: List[str], failure: int):
        super().__init__()
        self._failure = failure
        self._failing = failing
        self._log = log
        self._losses = losses

    def usable(self) -> bool:
        return True

    async def query(self, sql: str, params: List[Param], timeout: float) -> Coroutine[Reply]:
        self._log.append(f"{sql} [{len(params)}]")
        if self._losses:
            self._losses.pop()
            self.ready = False
            raise ConnectionLost("gone")
        if sql in self._failing:
            raise MySQLError("failed", self._failure)
        reply = Reply()
        if " RETURNING " in sql:
            reply._add_column("id")
            reply.rows.append([Optional[bytes](b"42")])
        elif sql.startswith("SELECT"):
            reply._add_column("id")
            reply._add_column("text")
            reply.rows.append([Optional[bytes](b"42"), None])
        elif sql.startswith(("UPDATE", "DELETE")):
            reply.matched_rows = 3
        return reply

    def transaction_ended(self, error: MySQLError) -> bool:
        return error.code == 1

    def close(self):
        self.ready = False

class FakeDriver(Driver):
    log: List[str]
    # An item for each query that loses its connection.
    losses: List[int]
    # Statements that fail and leave the connection ready.
    failing: List[str]
    # Their error code.
    failure: int

    def __init__(self):
        super().__init__()
        self.failure = 1
        self.failing = ["FAIL"]
        self.log = []
        self.losses = []

    async def connect(self, config: DatabaseConfig, timeout: float) -> Coroutine[Connection]:
        self.log.append("connect")
        conn: Connection = FakeConnection(self.log, self.losses, self.failing, self.failure)
        return conn

    def quote(self, name: str) -> str:
        return f'"{name}"'

    def null_safe_equal(self, column: str) -> str:
        return f"{self.quote(column)} IS NOT DISTINCT FROM ?"

    def insert(self, table: str, columns: List[str], key: str) -> str:
        if not columns:
            return f"INSERT INTO {self.quote(table)} DEFAULT VALUES RETURNING {self.quote(key)}"
        names = ", ".join([self.quote(column) for column in columns])
        return f"INSERT INTO {self.quote(table)} ({names}) VALUES (?) RETURNING {self.quote(key)}"

    def created_key(self, reply: Reply, given: Optional[int]) -> Optional[int]:
        value = reply.rows[0][0]
        return int(value.decode()) if value is not None else None

def fake_database():
    db = Database(pool_size=1, connect_timeout=0.2)
    driver = FakeDriver()
    db._driver = driver
    return db, driver

def test_mysql_sql():
    driver = MySQL()
    assert driver.quote("name") == "`name`"
    assert driver.null_safe_equal("name") == "`name` <=> ?"
    assert driver.insert("users", ["id", "name"], "id") == "INSERT INTO `users` (`id`, `name`) VALUES (?, ?)"
    assert driver.insert("users", [], "id") == "INSERT INTO `users` () VALUES ()"

def test_mysql_transaction_ended():
    conn = MySQLConnection(cobj())
    for code in (1205, 1206, 1213):
        assert conn.transaction_ended(MySQLError("lock", code))
    for code in (1062, 3572):
        assert not conn.transaction_ended(MySQLError("statement only", code))

def caught_as_old_name(error: QueryException) -> bool:
    try:
        raise error
    except MySQLTimeout:
        return isinstance(error, QueryTimeoutException)
    except ConnectionLost:
        return isinstance(error, LostConnectionException)
    except MySQLError:
        return True

def test_old_names():
    assert caught_as_old_name(QueryException("x"))
    assert caught_as_old_name(UniqueConstraintViolationException("x"))
    assert caught_as_old_name(DeadlockException("x"))
    assert caught_as_old_name(LostConnectionException("x"))
    assert caught_as_old_name(QueryTimeoutException("x"))
    try:
        raise MySQLError("text", 7)
    except QueryException as e:
        assert str(e) == "text" and e.code == 7 and e.database_message == "text"
        assert e.dialect == "" and e.sql == "" and len(e.values) == 0
    assert MySQLError("text").code == 0 and MySQLTimeout("text").code == 0 and ConnectionLost("text").code == 0

def test_values_can_be_read():
    items = [1, 2]
    error = QueryException("failed", 1)
    error._add_statement("mysql", "SELECT ?", [Param("it's"), Param(5), Param(None), Param(True), Param(items), Param(b"x")])
    assert repr(error.values) == '["it\'s", 5, None, True, [1, 2], b\'x\']', repr(error.values)

def test_mysql_error_classes():
    def is_plain(error: QueryException) -> bool:
        return not (isinstance(error, UniqueConstraintViolationException) or isinstance(error, DeadlockException)
                    or isinstance(error, LostConnectionException) or isinstance(error, QueryTimeoutException))
    assert isinstance(_error("x", 1062), UniqueConstraintViolationException)
    assert isinstance(_error("x", 1213), DeadlockException)
    for code in (2006, 2013, 1053, 4031):
        assert isinstance(_error("x", code), LostConnectionException)
    # A foreign key, a missing column value, MySQL's own time limits, syntax.
    for code in (1452, 1048, 1205, 3024, 1064):
        assert is_plain(_error("x", code)), str(code)

def test_mysql_created_key():
    driver = MySQL()
    reply = Reply()
    reply.last_insert_id = 5
    assert driver.created_key(reply, None) == 5
    assert driver.created_key(reply, 0) == 5, "MySQL generates a key for 0"
    assert driver.created_key(reply, 9) == 9
    reply.last_insert_id = 0
    assert driver.created_key(reply, 0) == 0

async def test_models_use_the_driver():
    before = Note.query().where("text", None)
    db, driver = fake_database()
    Model.use(db)
    assert before._select() == 'SELECT "id", "text" FROM "notes" WHERE "text" IS NOT DISTINCT FROM ?'
    assert Note.query().where("id", 1)._select() == 'SELECT "id", "text" FROM "notes" WHERE "id" = ?'
    page = Note.query().where("id", 1).order_by("text", "desc").order_by("id").limit(5).offset(10)
    assert page._select() == ('SELECT "id", "text" FROM "notes" WHERE "id" = ? '
                              'ORDER BY "text" DESC, "id" ASC LIMIT 5 OFFSET 10')
    await page.count()
    assert driver.log == ["connect", 'SELECT COUNT(*) FROM "notes" WHERE "id" = ? [1]']
    driver.log.clear()
    assert (await Note.query().create()).id == 42
    assert (await Note.query().create(text="x")).id == 42
    read = 'SELECT "id", "text" FROM "notes" WHERE "id" = ? [1]'
    assert driver.log == [
        'INSERT INTO "notes" DEFAULT VALUES RETURNING "id" [0]', read,
        'INSERT INTO "notes" ("text") VALUES (?) RETURNING "id" [1]', read,
    ]
    db.close()

async def test_changes_use_the_driver():
    db, driver = fake_database()
    Model.use(db)
    note = await Note.query().create(text="x")
    driver.log.clear()
    assert await note.update(text="y") == 3, "the rows that the driver matched"
    assert await note.delete() == 3
    assert await Note.query().where("text", None).where("id", 1).update(text="z") == 3
    assert await Note.query().where("text", "z").delete() == 3
    assert await Note.query().update_all(text=None) == 3
    assert await Note.query().delete_all() == 3
    assert driver.log == [
        'UPDATE "notes" SET "text" = ? WHERE "id" = ? [2]',
        'DELETE FROM "notes" WHERE "id" = ? [1]',
        'UPDATE "notes" SET "text" = ? WHERE "text" IS NOT DISTINCT FROM ? AND "id" = ? [3]',
        'DELETE FROM "notes" WHERE "text" = ? [1]',
        'UPDATE "notes" SET "text" = ? [1]',
        'DELETE FROM "notes" [0]',
    ]
    db.close()

async def test_only_reads_run_again():
    db, driver = fake_database()
    driver.losses.append(1)
    assert len(await db.fetch("SELECT ?", 1)) == 1
    assert driver.log == ["connect", "SELECT ? [1]", "connect", "SELECT ? [1]"]
    driver.log.clear()
    driver.losses.append(1)
    try:
        await db.execute("DELETE")
        assert False
    except ConnectionLost:
        pass
    assert driver.log == ["DELETE [0]"]
    db.close()

async def expect_not_open(statement):
    try:
        await statement
        assert False
    except MySQLError as e:
        assert "not open" in str(e)

async def test_transaction_ended_by_an_error():
    db, driver = fake_database()
    async with db.transaction() as tx:
        try:
            await tx.execute("FAIL")
            assert False
        except MySQLError as e:
            assert e.code == 1
        try:
            await tx.execute("DELETE")
            assert False
        except MySQLError as e:
            assert "not open" in str(e)
    assert driver.log == ["connect", "BEGIN [0]", "FAIL [0]", "ROLLBACK [0]"]
    db.close()

async def test_finished_transactions_send_nothing_more():
    db, driver = fake_database()
    async with db.transaction() as tx:
        await tx.commit()
    async with db.transaction() as tx:
        await tx.rollback()
    assert driver.log == ["connect", "BEGIN [0]", "COMMIT [0]", "BEGIN [0]", "ROLLBACK [0]"]
    db.close()

async def test_failed_commit_rolls_back():
    db, driver = fake_database()
    driver.failing.append("COMMIT")
    try:
        async with db.transaction() as tx:
            await tx.commit()
        assert False
    except MySQLError as e:
        assert e.code == 1
    assert driver.log == ["connect", "BEGIN [0]", "COMMIT [0]", "ROLLBACK [0]"]
    db.close()

async def test_failed_commit_ends_the_transaction():
    db, driver = fake_database()
    driver.failing.append("COMMIT")
    # `transaction_ended` is False for this error.
    driver.failure = 2
    async with db.transaction() as tx:
        try:
            await tx.commit()
            assert False
        except MySQLError as e:
            assert e.code == 2
        await expect_not_open(tx.execute("DELETE"))
        await expect_not_open(tx.commit())
    assert driver.log == ["connect", "BEGIN [0]", "COMMIT [0]", "ROLLBACK [0]"]
    db.close()

async def test_failed_rollback_closes_the_connection():
    db, driver = fake_database()
    driver.failing.append("ROLLBACK")
    async with db.transaction() as tx:
        await tx.execute("DELETE")
    await db.execute("DELETE")
    assert driver.log == ["connect", "BEGIN [0]", "DELETE [0]", "ROLLBACK [0]", "connect", "DELETE [0]"]
    db.close()

async def main():
    await test_models_use_the_driver()
    await test_changes_use_the_driver()
    await test_only_reads_run_again()
    await test_transaction_ended_by_an_error()
    await test_finished_transactions_send_nothing_more()
    await test_failed_commit_rolls_back()
    await test_failed_commit_ends_the_transaction()
    await test_failed_rollback_closes_the_connection()

test_mysql_sql()
test_mysql_transaction_ended()
test_old_names()
test_values_can_be_read()
test_mysql_error_classes()
test_mysql_created_key()
IOLoop().run(main())
print("driver_test ok")
