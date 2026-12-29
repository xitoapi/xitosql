"""The pool, shared by both sides: CPython and Codon run this same file. Only the
`connection` module next to it differs."""
import asyncio
from asyncio import Future
from collections import deque
from typing import Optional

from .connection import Connection, Reply, connect
from .errors import ConnectionLost, MySQLError, MySQLTimeout
from .sql import bind, is_read

_RECONNECT_DELAY = 0.05
# MySQL ends the whole transaction on a deadlock, and can on a lock timeout.
_ENDS_TRANSACTION = (1205, 1213)

class Row:
    _reply: Reply
    _index: int

    def __init__(self, reply: Reply, index: int):
        self._reply = reply
        self._index = index

    def _value(self, name: str):
        column = self._reply.columns.get(name, -1)
        if column < 0:
            raise KeyError(name)
        return self._reply.rows[self._index][column]

    def _text(self, name: str) -> str:
        value = self._value(name)
        if value is None:
            raise ValueError(f"{name} is NULL")
        return value.decode()

    def is_null(self, name: str) -> bool:
        return self._value(name) is None

    def get_str(self, name: str) -> str:
        """Any column as MySQL writes it, for example `2026-01-31 09:00:00`."""
        return self._text(name)

    def get_int(self, name: str) -> int:
        return int(self._text(name))

    def get_float(self, name: str) -> float:
        return float(self._text(name))

    def get_bool(self, name: str) -> bool:
        return int(self._text(name)) != 0

    def get_bytes(self, name: str) -> bytes:
        value = self._value(name)
        if value is None:
            raise ValueError(f"{name} is NULL")
        return value

class Result:
    affected_rows: int
    last_insert_id: int

    def __init__(self, affected_rows: int, last_insert_id: int):
        self.affected_rows = affected_rows
        self.last_insert_id = last_insert_id

def _rows(reply: Reply) -> list[Row]:
    return [Row(reply, i) for i in range(len(reply.rows))]

class Database:
    """A pool of connections, opened when first needed.

    `connect_timeout` limits the wait for a connection: for a free one when all
    are in use, and for MySQL to accept a new one. After a lost connection, reads
    are tried again for as long.
    """
    host: str
    port: int
    user: str
    password: str
    database: str
    connect_timeout: float
    query_timeout: float
    # Each query or transaction holds one of `pool_size` slots. A slot passes
    # straight to the longest waiter: if it were up for grabs, new requests
    # could keep overtaking a waiting one.
    _free: int
    _waiting: deque[tuple[float, Future[bool]]]
    _timer_set: bool
    _idle: list[Connection]
    _closed: bool

    def __init__(self, host: str = "127.0.0.1", port: int = 3306, user: str = "root", password: str = "",
                 database: str = "", pool_size: int = 10, connect_timeout: float = 5.0,
                 query_timeout: float = 30.0):
        if pool_size < 1:
            raise ValueError("pool_size must be at least 1")
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.connect_timeout = connect_timeout
        self.query_timeout = query_timeout
        self._free = pool_size
        self._waiting = deque[tuple[float, Future[bool]]]()
        self._timer_set = False
        self._idle = []
        self._closed = False

    async def fetch(self, sql: str, *args):
        """Runs a query and returns its rows."""
        return _rows(await self._run(sql, *args))

    async def execute(self, sql: str, *args):
        """Runs a statement and returns a `Result`."""
        reply = await self._run(sql, *args)
        return Result(reply.affected_rows, reply.last_insert_id)

    def transaction(self):
        """Use with `async with`. Rolls back unless you call `commit()`."""
        return Transaction(self)

    def close(self):
        """Closes idle connections now, and the others when they are released."""
        self._closed = True
        while self._idle:
            self._idle.pop().close()

    def _now(self) -> float:
        return asyncio.get_running_loop().time()

    async def _run(self, sql: str, *args):
        # A lost connection does not tell whether the statement ran, so only
        # reads can safely run again.
        safe = is_read(sql)
        give_up = 0.0
        while True:
            conn = await self._acquire()
            try:
                return await conn.query(bind(sql, conn.backslash_escapes(), *args), self.query_timeout)
            except ConnectionLost:
                give_up = give_up or self._now() + self.connect_timeout
                if not safe or self._now() >= give_up:
                    raise
            finally:
                self._release(conn)
            await asyncio.sleep(_RECONNECT_DELAY)

    async def _begin(self):
        give_up = 0.0
        while True:
            conn = await self._acquire()
            started = False
            try:
                await conn.query("START TRANSACTION", self.query_timeout)
                started = True
                return conn
            except ConnectionLost:
                give_up = give_up or self._now() + self.connect_timeout
                if self._now() >= give_up:
                    raise
            finally:
                if not started:
                    self._release(conn)
            await asyncio.sleep(_RECONNECT_DELAY)

    async def _acquire(self):
        if self._closed:
            raise MySQLError("the database is closed")
        deadline = self._now() + self.connect_timeout
        if self._free > 0:
            self._free -= 1
        else:
            await self._wait_for_slot(deadline)
        connected = False
        try:
            conn = await self._connection(deadline)
            connected = True
            return conn
        finally:
            if not connected:
                self._free_slot()

    async def _wait_for_slot(self, deadline: float):
        waiter = Future[bool](loop=asyncio.get_running_loop())
        self._waiting.append((deadline, waiter))
        self._set_timer()
        resumed = False
        try:
            granted = await waiter
            resumed = True
        finally:
            # Cancelled just after it was given the slot.
            if not resumed and waiter.done() and not waiter.cancelled() and waiter.result():
                self._free_slot()
        if not granted:
            raise MySQLTimeout(f"no free connection within {self.connect_timeout} seconds")

    def _set_timer(self):
        # One timer for all waiters. Codon keeps a cancelled timer until its time
        # comes, so one for each would pile up under load.
        if not self._timer_set and self._waiting:
            self._timer_set = True
            loop = asyncio.get_running_loop()
            loop.call_later(max(self._waiting[0][0] - loop.time(), 0.0), self._expire_waiters)

    def _expire_waiters(self):
        self._timer_set = False
        now = self._now()
        while self._waiting and self._waiting[0][0] <= now:
            waiter = self._waiting.popleft()[1]
            if not waiter.done():
                waiter.set_result(False)
        self._set_timer()

    def _free_slot(self):
        while self._waiting:
            waiter = self._waiting.popleft()[1]
            if not waiter.done():
                waiter.set_result(True)
                return
        self._free += 1

    async def _connection(self, deadline: float):
        while self._idle:
            conn = self._idle.pop()
            # MySQL closes connections when it restarts or they are idle too
            # long. Nothing was sent on them yet, so any statement can move on.
            if conn.usable():
                return conn
            conn.close()
        while True:
            try:
                return await connect(self.host, self.port, self.user, self.password, self.database,
                                     max(deadline - self._now(), _RECONNECT_DELAY))
            except ConnectionLost:
                if self._now() + _RECONNECT_DELAY >= deadline:
                    raise
            await asyncio.sleep(_RECONNECT_DELAY)

    def _release(self, conn: Connection):
        if conn.ready and not self._closed:
            self._idle.append(conn)
        else:
            conn.close()
        self._free_slot()

class Transaction:
    _db: Database
    _conn: Optional[Connection]
    _open: bool

    def __init__(self, db: Database):
        self._db = db
        self._conn = None
        self._open = False

    async def __aenter__(self):
        self._conn = await self._db._begin()
        self._open = True
        return self

    async def __aexit__(self, *error):
        conn = self._conn
        if conn is None:
            return
        self._conn = None
        try:
            if conn.ready and self._open:
                await conn.query("ROLLBACK", self._db.query_timeout)
        except MySQLError:
            pass
        finally:
            self._open = False
            self._db._release(conn)

    async def fetch(self, sql: str, *args):
        return _rows(await self._run(sql, *args))

    async def execute(self, sql: str, *args):
        reply = await self._run(sql, *args)
        return Result(reply.affected_rows, reply.last_insert_id)

    async def commit(self):
        await self._end("COMMIT")

    async def rollback(self):
        await self._end("ROLLBACK")

    async def _end(self, sql: str):
        await self._run(sql)
        self._open = False

    async def _run(self, sql: str, *args):
        conn = self._conn
        if conn is None or not self._open:
            raise MySQLError("the transaction is not open")
        try:
            return await conn.query(bind(sql, conn.backslash_escapes(), *args), self._db.query_timeout)
        except MySQLError as error:
            # Anything sent after this would be saved at once, outside it.
            if error.code in _ENDS_TRANSACTION or not conn.ready:
                self._open = False
            raise
