<h1 align="center">xitosql</h1>

<p align="center">
    A compiled-only, non-blocking MySQL driver for <a href="https://github.com/fastapi-startkit/xito">Xito</a>, built on <a href="https://docs.exaloop.io/">Codon</a> and MySQL's <code>libmysqlclient</code> non-blocking C API.
</p>

<p align="center">
    <a href="https://github.com/fastapi-startkit/xito"><img src="https://img.shields.io/badge/framework-Xito-blue.svg" alt="Xito"></a>
    <a href="#installation"><img src="https://img.shields.io/badge/mysql-libmysqlclient%20%3E%3D%208.0-00758F.svg" alt="libmysqlclient >= 8.0"></a>
    <a href="#installation"><img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey.svg" alt="Runs on macOS and Linux"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT license"></a>
</p>

## Introduction

`xitosql` is a compiled-only, non-blocking MySQL driver for [Xito](https://github.com/fastapi-startkit/xito). Built on [Codon](https://docs.exaloop.io/) and MySQL's `libmysqlclient` non-blocking C API, it runs queries and result reads asynchronously on Xito's event loop instead of blocking worker threads (see [Limits](#limits) for hostname lookup while connecting).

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

> **Note:** A transaction rolls back unless you call `commit()`. Codon does not tell `async with` whether its block failed, so the driver cannot commit for you.

## Installation

Install the package with `pip`:

```bash
pip install xitosql
```

`xito build` discovers `xitosql` automatically via the `xito.packages` entry point.

### System Requirements

The compiled binary loads `libmysqlclient` **8.0 or later** at startup:

| Platform | Command |
|---|---|
| macOS | `brew install mysql-client` |
| Ubuntu / Debian | `apt install libmysqlclient21` or `apt install libmysqlclient-dev` |

MariaDB's client library does not work: it lacks MySQL's non-blocking C API functions (`mysql_real_connect_nonblocking`, `mysql_real_query_nonblocking`, `mysql_store_result_nonblocking`, `mysql_next_result_nonblocking`).

If `libmysqlclient` is installed in a non-standard location, set `XITOSQL_LIBRARY` to its path.

## Development Workflow

`xitosql` is compiled-only. CPython dev mode (such as `python app.py`) is not supported, and importing `xitosql` in CPython raises an `ImportError`.

Use Xito's compiled workflow during both development and release:

```bash
xito check app.py   # fast non-release compile check
xito build app.py   # build the native binary into build/app
build/app           # run the compiled app
```

## Connections

Configure `Database` with keyword arguments or a connection URL:

```python
from xitosql import Database

# Keyword arguments
db = Database(host="127.0.0.1", port=3306, user="app", password="secret", database="shop")

# Connection URL (positional or explicit from_url)
db = Database("mysql://app:secret@127.0.0.1:3306/shop?pool_size=20&connect_timeout=5.0")
db = Database.from_url("mysql://app:secret@127.0.0.1:3306/shop", pool_size=20)
```

### Connection URL Format

```text
scheme[+driver]://[user[:password]@]host[:port][/database][?param=value&...]
```

- **Supported schemes:** `mysql://` and `mysql+libmysqlclient://` (default port `3306`, default user `root`). Unsupported dialects or drivers raise `ValueError`.
- **IPv6 hosts:** Enclose IPv6 addresses in brackets, for example `mysql://app:secret@[::1]:3306/shop`.
- **Query parameters:** `pool_size`, `connect_timeout`, and `query_timeout`. Unknown or invalid parameters raise `ValueError`.
- **Keyword overrides:** Explicit keyword arguments override values parsed from the URL (for example `Database(url, password="override", pool_size=20)`).
- **Percent-encoding:** Percent-encode reserved characters in usernames, passwords, database names, and query values (`@` as `%40`, `:` as `%3A`, `/` as `%2F`, `%` as `%25`, `#` as `%23`).

### Pool Settings

The pool opens connections on demand up to `pool_size` and serves waiting requests in FIFO order. Each worker process maintains its own pool, so MySQL sees up to `pool_size` × workers connections. Call `db.close()` to close idle connections immediately and active connections as they are released.

| Setting | Default | Description |
|---|---|---|
| `pool_size` | `10` | Maximum concurrent connections per worker |
| `connect_timeout` | `5.0` seconds | Wait time for a free connection slot and for MySQL to accept a new connection |
| `query_timeout` | `30.0` seconds | Execution limit for a single statement |

## Queries, Values, and Rows

### Parameters

`?` placeholders accept `None`, `bool`, `int`, `float`, `str`, `bytes`, or a non-empty `list` for `IN (?)`. Passing an empty list raises `ValueError`.

Because `libmysqlclient` has no non-blocking prepared statements, the driver writes bound values into the SQL statement as literals, quoted and escaped for the session's SQL mode. Never build SQL from user input yourself, and note that `?` cannot stand for a table or column name.

### Reading Rows and Results

`await db.fetch(sql, *args)` returns `list[Row]`, and `await db.execute(sql, *args)` returns a `Result` with `affected_rows` and `last_insert_id`.

| Method | Return type | Notes |
|---|---|---|
| `row.get_str(name)` | `str` | Any column as MySQL writes it (e.g. `2026-01-31 09:00:00` for a datetime) |
| `row.get_int(name)` | `int` | Integer value |
| `row.get_float(name)` | `float` | Floating-point value |
| `row.get_bool(name)` | `bool` | Boolean value (`!= 0`) |
| `row.get_bytes(name)` | `bytes` | Raw column bytes |
| `row.is_null(name)` | `bool` | Whether the column value is `NULL` |

## Reconnection and Errors

When MySQL restarts, requests wait for it for up to `connect_timeout`. If a connection is lost:

- **While idle:** it is replaced transparently and nothing fails.
- **During a `SELECT`:** the query is retried for up to `connect_timeout`.
- **During any other statement or inside a transaction:** `ConnectionLost` is raised, because the statement may already have run.

All driver and server errors inherit from `MySQLError` (with MySQL's error number in `error.code`, or `0` when raised by the driver):

| Exception | Description |
|---|---|
| `MySQLError` | Base exception for MySQL and driver errors (`code: int`) |
| `ConnectionLost` | Subclass of `MySQLError`; connection failed or could not be opened |
| `MySQLTimeout` | Subclass of `MySQLError`; timed out waiting for a connection or query reply |

## Limits

- After a query timeout the connection is closed, but MySQL may still finish running the statement.
- Looking up a hostname blocks the event loop while connecting; using an IP address does not.
- Connections use TLS if the server offers it, but the server certificate is not verified.
- `SET SESSION` changes persist on a connection when it returns to the pool.
- A `SELECT` with side effects (such as calling a function that writes) may execute more than once if the connection is lost.

## Testing

With Xito and `xitosql` installed, run the test suite against a MySQL 8.4 instance you can restart:

```bash
docker run -d --name xitosql-test -e MYSQL_ROOT_PASSWORD=secret -p 3307:3306 mysql:8.4
DB_PORT=3307 DB_PASSWORD=secret DB_RESTART="docker restart xitosql-test" python tests/run.py
```

The test suite uses a database named `xito_test`.

## Contributing

Contributions are welcome. Please open an [issue](https://github.com/xitoapi/xitosql/issues) to discuss a change before sending a pull request.

## Code of Conduct

In order to ensure that the Xito community is welcoming to all, please treat fellow contributors with respect and maintain constructive, inclusive discussions across issues, pull requests, and community channels.

## Security Vulnerabilities

If you discover a security vulnerability within `xitosql`, please report it privately via [GitHub Security Advisories](https://github.com/xitoapi/xitosql/security/advisories/new) rather than opening a public issue. All security vulnerabilities will be promptly addressed.

## License

`xitosql` is open-sourced software licensed under the [MIT license](LICENSE).
