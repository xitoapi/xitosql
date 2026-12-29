# xitosql

A compiled-only, non-blocking MySQL driver for [Xito](https://github.com/fastapi-startkit/xito), built on Codon and MySQL's `libmysqlclient` non-blocking C API. Queries and result reads run asynchronously on Xito's event loop instead of blocking worker threads (see [Limits](#limits) for hostname lookup while connecting).

```python
from xitosql import Database

db = Database(host="127.0.0.1", user="app", password="secret", database="shop")

async def cheap_items(limit: int):
    rows = await db.fetch("SELECT id, name FROM items WHERE price < ?", limit)
    return [(row.get_int("id"), row.get_str("name")) for row in rows]

async def add_item(name: str):
    result = await db.execute("INSERT INTO items (name) VALUES (?)", name)
    return result.last_insert_id

async def move_stock(source: int, target: int):
    async with db.transaction() as tx:
        await tx.execute("UPDATE items SET stock = stock - 1 WHERE id = ?", source)
        await tx.execute("UPDATE items SET stock = stock + 1 WHERE id = ?", target)
        await tx.commit()
```

**A transaction rolls back unless you call `commit()`.** Codon does not tell `async with` whether its block failed, so the driver cannot commit for you.

## Install

```bash
pip install xitosql
```

`xito build` finds the package automatically via the `xito.packages` entry point.

The compiled binary loads `libmysqlclient` 8.0 or later at startup:

- macOS: `brew install mysql-client`
- Ubuntu: `apt install libmysqlclient21`, or `libmysqlclient-dev`

MariaDB's client library does not work: it lacks MySQL's non-blocking functions (`mysql_real_connect_nonblocking`, `mysql_real_query_nonblocking`, `mysql_store_result_nonblocking`, `mysql_next_result_nonblocking`). If `libmysqlclient` is installed in a non-standard location, set `XITOSQL_LIBRARY` to its path.

## Development workflow

`xitosql` is compiled-only. CPython dev mode (such as `python app.py`) is not supported, and importing `xitosql` in CPython raises an `ImportError`.

Use Xito's compiled workflow during development as well as release:

```bash
xito check app.py   # fast non-release compile check
xito build app.py   # build the native binary into build/app
build/app           # run the compiled app
```

## Values

`?` takes `None`, `bool`, `int`, `float`, `str`, `bytes`, or a list for `IN (?)`. An empty list is an error.

`libmysqlclient` has no non-blocking prepared statements, so the driver writes the values into the SQL itself, quoted and escaped for the session's SQL mode. Never build SQL from user input yourself, and note that `?` cannot stand for a table or column name.

A row has `get_str`, `get_int`, `get_float`, `get_bool`, `get_bytes` and `is_null`. `get_str` returns any column as MySQL writes it, for example `2026-01-31 09:00:00` for a date.

## Connections

You can configure `Database` with keyword arguments or a connection URL:

```python
from xitosql import Database

# Keyword arguments
db = Database(host="127.0.0.1", port=3306, user="app", password="secret", database="shop")

# Connection URL (positional or explicit from_url)
db = Database("mysql://app:secret@127.0.0.1:3306/shop?pool_size=20&connect_timeout=5.0")
db = Database.from_url("mysql://app:secret@127.0.0.1:3306/shop", pool_size=20)
```

URL format: `scheme[+driver]://[user[:password]@]host[:port][/database][?param=value&...]`

- Supported schemes: `mysql://` and `mysql+libmysqlclient://` (default port `3306`, default user `root`). Unsupported dialects or drivers raise `ValueError`.
- Enclose IPv6 addresses in brackets, for example `mysql://app:secret@[::1]:3306/shop`.
- Supported query parameters: `pool_size`, `connect_timeout`, `query_timeout`. Unknown or invalid query parameters raise `ValueError`.
- Explicit keyword arguments override values from the URL (for example `Database(url, password="override", pool_size=20)`).
- Percent-encode reserved characters in usernames, passwords, database names, and query values (such as `@` as `%40`, `:` as `%3A`, `/` as `%2F`, `%` as `%25`, and `#` as `%23`).

The pool opens connections when they are needed, up to `pool_size` (10), and serves requests in the order they came. Each worker has its own pool, so MySQL sees up to `pool_size` × workers connections.

| Setting | Default | Limits |
|---|---|---|
| `connect_timeout` | 5 seconds | the wait for a free connection, and for MySQL to accept a new one |
| `query_timeout` | 30 seconds | one statement |

When MySQL restarts, requests wait for it for up to `connect_timeout`. If a connection is lost:

- while idle, it is replaced, and nothing fails;
- during a `SELECT`, the query runs again, for up to `connect_timeout`;
- during any other statement or in a transaction, you get `ConnectionLost`, because the statement may already have run.

Errors are `MySQLError`, with MySQL's number in `code`, and its subclasses `ConnectionLost` and `MySQLTimeout`.

## Limits

- After a query timeout the connection is closed, but MySQL may still finish the statement.
- Looking up a host name blocks the event loop while connecting. An IP address does not.
- Connections use TLS if the server offers it, but the certificate is not checked.
- `SET SESSION` stays on that connection when it returns to the pool.
- A `SELECT` that has side effects, such as calling a function that writes, may run more than once if the connection is lost.

## Test

With Xito and `xitosql` installed, against a MySQL you can restart:

```bash
docker run -d --name xitosql-test -e MYSQL_ROOT_PASSWORD=secret -p 3307:3306 mysql:8.4
DB_PORT=3307 DB_PASSWORD=secret DB_RESTART="docker restart xitosql-test" python tests/run.py
```

The tests use a database named `xito_test`.
