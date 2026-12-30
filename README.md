<p align="center">
    <picture>
        <source media="(prefers-color-scheme: dark)" srcset="art/logo-dark.svg">
        <source media="(prefers-color-scheme: light)" srcset="art/logo-light.svg">
        <img src="art/logo-light.svg" alt="XitoSQL" width="216">
    </picture>
</p>

<p align="center">
    <a href="https://github.com/fastapi-startkit/xito"><img src="https://img.shields.io/badge/framework-Xito-blue.svg" alt="Xito"></a>
    <a href="https://dev.mysql.com/doc/c-api/8.0/en/"><img src="https://img.shields.io/badge/mysql-libmysqlclient%20%3E%3D%208.0-00758F.svg" alt="libmysqlclient >= 8.0"></a>
    <a href="https://github.com/fastapi-startkit/xito/blob/main/SETUP.md#requirements"><img src="https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey.svg" alt="Runs on macOS and Linux"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="MIT license"></a>
</p>

## Introduction

XitoSQL is a compiled-only, non-blocking MySQL driver for [Xito](https://github.com/fastapi-startkit/xito), built on [Codon](https://docs.exaloop.io/) and MySQL's `libmysqlclient` non-blocking C API. It runs connection pooling, queries, result reads, and transactions asynchronously on Xito's event loop without blocking worker threads.

## Official Documentation

Documentation for XitoSQL and Xito can be found on the [FastAPI Startkit website](https://fastapi-startkit.github.io/docs/xito).

## Changing and Deleting Models

```python
post = await Post.query().where("id", post_id).first()
if post is not None:
    await post.update(title="New title", body="New text")
    await post.delete()

await Post.query().where("user_id", 3).update(title="New title")
await Post.query().where("user_id", 3).delete()

await Post.query().update_all(title="New title")
await Post.query().delete_all()
```

- **Result:** each call returns the number of rows that matched, and 0 if none did. A row that already had the new values counts too, unlike in `affected_rows` of `db.execute()`.
- **Instances:** `post.update()` writes only the given fields, and changes them on `post` too. If the row is gone it returns 0 and leaves `post` as it was. `post.delete()` leaves the values of `post`. A relation that is already loaded is not loaded again when its key changes.
- **Checked by the compiler:** the names and types of the fields. `None` is only for fields declared with `| None`. The primary key cannot be changed.
- **Numbers and text:** `where()` refuses a number or a bool for a `str` or `bytes` field, because MySQL would read most texts as 0 and match them. For a `Param` this is a `TypeError` at run time.
- **Names:** a model cannot have a field named `update` or `delete`. Read and write such a column with `db.fetch()` and `db.execute()`. A model cannot have its own `__init__` either.
- **Inheritance:** a model can extend another model, over several levels or from several parents. It inherits the fields with their defaults, relations and primary key, and a `__table__`. Without a `__table__` its table is named after itself, and every table needs the columns of all inherited fields.
- **Variable of a parent type:** `animal.update()` and `animal.delete()` change the row of the real model, so a `Dog` passed as `animal: Animal` changes `dogs`. `update()` accepts only the fields of `Animal` there. If you built the instance yourself and the program has not yet loaded or created a `Dog` through a query, they raise `TypeError`. `Animal.query()` only reads and changes `animals`.
- **Whole table:** `update()` and `delete()` on a query without `where()` do not compile. Use `update_all()` and `delete_all()`.
- **Order, limit and relations:** a query with `with_()`, `order_by()`, `limit()` or `offset()` raises `ValueError` instead of changing rows.
- **Children:** deleting a parent does not delete its `HasMany` rows. If a foreign key forbids the deletion, it raises `QueryException`.

## Contributing

Contributions are welcome. Please open an [issue](https://github.com/xitoapi/xitosql/issues) to discuss a change before sending a pull request.

## Code of Conduct

In order to ensure that the FastAPI Startkit community is welcoming to all, please treat fellow contributors with respect and maintain constructive, inclusive discussions across issues, pull requests, and community channels.

## Security Vulnerabilities

If you discover a security vulnerability within XitoSQL, please report it privately via [GitHub Security Advisories](https://github.com/xitoapi/xitosql/security/advisories/new) rather than opening a public issue. All security vulnerabilities will be promptly addressed.

## License

XitoSQL is open-sourced software licensed under the [MIT license](LICENSE).
