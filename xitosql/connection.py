"""A connection on CPython, through aiomysql."""
import asyncio

import aiomysql
from pymysql.constants import CLIENT, SERVER_STATUS

from .errors import ConnectionLost, MySQLTimeout, mysql_error

class Reply:
    def __init__(self, columns, rows, affected_rows, last_insert_id):
        self.columns = columns
        self.rows = rows
        self.affected_rows = affected_rows
        self.last_insert_id = last_insert_id

def _translate(error):
    if len(error.args) > 1:
        return mysql_error(str(error.args[1]), error.args[0])
    return ConnectionLost(str(error))

class Connection:
    def __init__(self, conn):
        self._conn = conn
        # False while a query runs, and for good if it did not finish.
        self.ready = True

    def usable(self):
        return not self._conn._reader.at_eof() and self._conn._reader.exception() is None

    def backslash_escapes(self):
        return not self._conn.server_status & SERVER_STATUS.SERVER_STATUS_NO_BACKSLASH_ESCAPES

    async def query(self, sql, timeout):
        if not self.ready:
            raise RuntimeError("the connection is in use or lost")
        self.ready = False
        try:
            reply = await asyncio.wait_for(self._query(sql), timeout)
        except asyncio.TimeoutError:
            self.close()
            raise MySQLTimeout(f"no answer within {timeout} seconds") from None
        except (aiomysql.MySQLError, OSError, asyncio.IncompleteReadError) as error:
            translated = _translate(error)
            self.ready = not isinstance(translated, ConnectionLost)
            raise translated from None
        self.ready = True
        return reply

    async def _query(self, sql):
        async with self._conn.cursor() as cursor:
            await cursor.execute(sql)
            columns = {column[0]: i for i, column in enumerate(cursor.description or ())}
            return Reply(columns, await cursor.fetchall() if columns else [], cursor.rowcount, cursor.lastrowid)

    def close(self):
        self.ready = False
        self._conn.close()

async def connect(host, port, user, password, database, timeout):
    # No decoders, so that every value arrives as MySQL writes it, as in Codon.
    conn = aiomysql.Connection(host=host, port=port, user=user, password=password, db=database or None,
                               charset="utf8mb4", use_unicode=False, autocommit=True, conv={})
    # aiomysql.connect() always lets one string hold several statements, which
    # would make an injection worse. libmysqlclient refuses them by default.
    conn.client_flag &= ~CLIENT.MULTI_STATEMENTS
    connected = False
    try:
        await asyncio.wait_for(conn._connect(), timeout)
        connected = True
        return Connection(conn)
    except asyncio.TimeoutError:
        raise MySQLTimeout(f"could not connect to {host}:{port} within {timeout:.1f} seconds") from None
    except (aiomysql.MySQLError, OSError, asyncio.IncompleteReadError) as error:
        raise _translate(error) from None
    finally:
        if not connected:
            conn.close()
