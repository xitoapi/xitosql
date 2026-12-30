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

## Models

A model describes a table. Give the models a database once, then query them:

```python
import os
from xito.loop import IOLoop
from xitosql import BelongsTo, Database, Field, HasMany, Model

class Post(Model):
    id: int = Field(primary_key=True)
    user_id: int
    title: str | None

class User(Model):
    id: int = Field(default=None, primary_key=True)
    name: str | None

    posts: list[Post] | None = HasMany(model=Post, foreign_key="user_id", local_key="id")

class PostWithUser(Model):
    __table__ = "posts"
    id: int
    user_id: int
    title: str | None

    user: User | None = BelongsTo(model=User, local_key="user_id", foreign_key="id")

async def main():
    Model.use(Database(host="127.0.0.1", password=os.getenv("DB_PASSWORD", default=""), database="app"))

    user = await User.query().create()                      # or create(name="Asha")
    await Post.query().create(user_id=user.id, title="Hello")

    users = await User.query().where("name", None).get()    # a list
    found = await User.query().where("id", user.id).first() # one user, or None

    users = await User.query().with_(User.posts).get()      # users with their posts
    await user.with_(User.posts).get()                      # loads the posts of this user
    post = await PostWithUser.query().with_(PostWithUser.user).first()

IOLoop().run(main())
```

- **Tables:** `ReviewLog` uses the table `review_logs`. Set `__table__` for another name. XitoSQL does not create tables.
- **Fields:** `int`, `float`, `bool`, `str` and `bytes`, with `| None` for columns that can be NULL. The primary key is the field with `primary_key=True`, or else `id`.
- **`create()`** inserts the values and defaults you give, leaves the other columns to MySQL, and returns the row read back from the table.
- **`where()`** compares with `=`, and several calls are joined with `AND`. Values are always sent as parameters.
- **`HasMany`:** `foreign_key` is the column on the related model and `local_key` the column on this one. It loads a list.
- **`BelongsTo`:** `local_key` is the column on this model and `foreign_key` the column on the related one. It loads one instance, or `None`.
- A relation is `None` until you load it with `with_()`. Wrong field, key and relation names are compile errors.

Known limits:

- Two models cannot refer to each other, because Codon needs a class to be defined before it is used. For the other direction, declare a second class for the same table, like `PostWithUser` above.
- `where()` returns a query of a new type, so `query = query.where(...)` on an existing variable, for example inside an `if`, does not compile.

## Contributing

Contributions are welcome. Please open an [issue](https://github.com/xitoapi/xitosql/issues) to discuss a change before sending a pull request.

## Code of Conduct

In order to ensure that the FastAPI Startkit community is welcoming to all, please treat fellow contributors with respect and maintain constructive, inclusive discussions across issues, pull requests, and community channels.

## Security Vulnerabilities

If you discover a security vulnerability within XitoSQL, please report it privately via [GitHub Security Advisories](https://github.com/xitoapi/xitosql/security/advisories/new) rather than opening a public issue. All security vulnerabilities will be promptly addressed.

## License

XitoSQL is open-sourced software licensed under the [MIT license](LICENSE).
