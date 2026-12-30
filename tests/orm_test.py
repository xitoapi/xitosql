import asyncio
import os
from typing import Optional
from xito.loop import IOLoop
from xitosql import BelongsTo, Database, Field, HasMany, Model, MySQLError, Param, QueryException, UniqueConstraintViolationException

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
    user_id: int | None
    title: str | None

    user: User | None = BelongsTo(model=User, local_key="user_id", foreign_key="id")

class ReviewLog(Model):
    code: str = Field(primary_key=True)
    score: float = 1.5
    active: bool = Field(default=True)
    data: bytes | None
    status: str

class Setting(Model):
    id: int = Field(default=7, primary_key=True)
    value: str | None

class Locale(Model):
    code: str = Field(default="", primary_key=True)
    number: int | None

class Reading(Model):
    id: int
    value: float | None
    note: str | None

class Author(Model):
    id: int
    name: str

class Book(Model):
    id: int
    author_id: int
    title: str

class Owner(Model):
    id: int
    name: str

class Animal(Model):
    id: int
    name: str
    weight: float = 1.5
    owner_id: int | None

    owner: Owner | None = BelongsTo(model=Owner, local_key="owner_id", foreign_key="id")

    async def rename(self, name: str):
        return await self.update(name=name)

class Dog(Animal):
    breed: str = "mutt"

class Puppy(Dog):
    __table__ = "young_dogs"
    age: int | None

class Chipped(Animal):
    chip: str = Field(primary_key=True)

class Tagged(Model):
    tag: str | None

class TaggedAnimal(Tagged, Animal):
    note: str | None

class Category(Model):
    id: int

class HTTPBox(Model):
    id: int

def test_table_names():
    assert User.query()._select() == "SELECT `id`, `name` FROM `users`"
    assert ReviewLog.query()._select() == "SELECT `code`, `score`, `active`, `data`, `status` FROM `review_logs`"
    assert PostWithUser.query()._select() == "SELECT `id`, `user_id`, `title` FROM `posts`"
    assert Category.query()._select() == "SELECT `id` FROM `categories`"
    assert HTTPBox.query()._select() == "SELECT `id` FROM `http_boxes`"

def test_where_sql():
    query = User.query().where("id", 1).where("name", "x' OR 1=1")
    assert query._select() == "SELECT `id`, `name` FROM `users` WHERE `id` = ? AND `name` = ?"
    assert query._args == (1, "x' OR 1=1")
    assert User.query().where("name", None)._select() == "SELECT `id`, `name` FROM `users` WHERE `name` <=> ?"

def test_where_param_sql():
    assert User.query().where("name", Param(None))._select() == User.query().where("name", None)._select()

def test_where_rejects_a_list_in_a_param():
    try:
        User.query().where("id", Param([1, 2]))
        assert False
    except TypeError as e:
        assert "where() takes one value" in str(e)
    ids: Param | None = Param([1, 2])
    try:
        User.query().where("id", ids)
        assert False
    except TypeError as e:
        assert "where() takes one value" in str(e)

def refuses(column: Literal[str], value) -> bool:
    try:
        ReviewLog.query().where(column, value)
        return False
    except TypeError as e:
        return "so where() needs" in str(e)

def test_where_checks_a_param_in_an_optional():
    for value in (0, 0.0, False):
        param: Param | None = Param(value)
        nested: Optional[Optional[Param]] = Optional[Optional[Param]](param)
        assert refuses("data", param) and refuses("status", param)
        assert refuses("data", nested) and refuses("status", nested)
        assert not refuses("score", param)
    for param in [Optional[Param](Param("x")), Optional[Param](Param(b"x")), Optional[Param](Param(None)), Optional[Param]()]:
        assert not refuses("data", param) and not refuses("status", param)

def test_where_takes_a_union():
    text: str | bytes = "x"
    number: int | float = 1
    assert ReviewLog.query().where("data", text)._select() == ReviewLog.query().where("data", "x")._select()
    assert ReviewLog.query().where("score", number)._select() == ReviewLog.query().where("score", 1)._select()

def test_where_leaves_the_original_query():
    base = User.query()
    base.where("id", 1)
    assert base._select() == "SELECT `id`, `name` FROM `users`"

USERS = "SELECT `id`, `name` FROM `users`"

def test_order_and_limit_sql():
    assert User.query().order_by("id")._select() == USERS + " ORDER BY `id` ASC"
    assert (User.query().order_by("name", "desc").order_by("id", "asc")._select()
            == USERS + " ORDER BY `name` DESC, `id` ASC")
    assert User.query().limit(10)._select() == USERS + " LIMIT 10"
    assert User.query().limit(0)._select() == USERS + " LIMIT 0"
    assert User.query().limit(10).limit(5).offset(20).offset(0)._select() == USERS + " LIMIT 5"
    assert User.query().offset(3)._select() == USERS + " LIMIT 9223372036854775807 OFFSET 3"
    query = User.query().offset(20).limit(10).order_by("id").with_(User.posts).where("name", "a")
    assert query._select() == USERS + " WHERE `name` = ? ORDER BY `id` ASC LIMIT 10 OFFSET 20"
    assert query._args == ("a",) and query._relations == ["posts"]

def test_order_and_limit_keep_the_type_and_the_original_query():
    base = User.query().where("name", "a")
    query = base
    for wanted in (False, True):
        if wanted:
            query = query.order_by("id", "desc").limit(2).offset(1).with_(User.posts)
    assert query._select() == USERS + " WHERE `name` = ? ORDER BY `id` DESC LIMIT 2 OFFSET 1"
    assert base._select() == USERS + " WHERE `name` = ?" and base._relations == []

def test_negative_limit_and_offset():
    try:
        User.query().limit(-1)
        assert False
    except ValueError as e:
        assert "limit() needs a number that is not negative, not -1" in str(e)
    try:
        User.query().offset(-5)
        assert False
    except ValueError as e:
        assert "offset() needs a number that is not negative, not -5" in str(e)

async def test_no_database():
    try:
        await User.query().get()
        assert False
    except RuntimeError as e:
        assert "Model.use" in str(e)

async def create_tables(db):
    for table in ("books", "authors", "readings", "users", "posts", "review_logs", "settings", "locales"):
        await db.execute(f"DROP TABLE IF EXISTS {table}")
    await db.execute("CREATE TABLE users (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100))")
    await db.execute("CREATE TABLE posts (id INT AUTO_INCREMENT PRIMARY KEY, user_id INT, title VARCHAR(100))")
    await db.execute("CREATE TABLE review_logs (code VARCHAR(20) PRIMARY KEY, score DOUBLE NOT NULL, "
                     "active BOOL NOT NULL, data BLOB, status VARCHAR(20) NOT NULL DEFAULT 'new')")

    await db.execute("CREATE TABLE settings (id INT PRIMARY KEY, value VARCHAR(20))")
    await db.execute("CREATE TABLE readings (id INT AUTO_INCREMENT PRIMARY KEY, value DOUBLE, note VARCHAR(20))")
    await db.execute("CREATE TABLE authors (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100) NOT NULL)")
    await db.execute("CREATE TABLE books (id INT AUTO_INCREMENT PRIMARY KEY, author_id INT NOT NULL, "
                     "title VARCHAR(100) NOT NULL, FOREIGN KEY (author_id) REFERENCES authors (id))")
    await db.execute("CREATE TABLE locales (code VARCHAR(5) PRIMARY KEY, number INT AUTO_INCREMENT UNIQUE)")

async def test_create(db):
    empty = await User.query().create()
    assert empty.id == 1 and empty.name is None and empty.posts is None
    named = await User.query().create(name="Asha")
    assert named.id == 2 and named.name == "Asha"
    null = await User.query().create(name=None)
    assert null.id == 3 and null.name is None
    chosen = await User.query().create(id=10, name="Bina")
    assert chosen.id == 10 and chosen.name == "Bina"
    unset: int | None = None
    assert (await User.query().create(id=unset)).id == 11
    assert (await User.query().create(id=0)).id == 12, "MySQL generates a key for 0"
    assert (await db.fetch("SELECT COUNT(*) n FROM users"))[0].get_int("n") == 6
    try:
        await User.query().create(id=10)
        assert False
    except MySQLError as e:
        assert e.code == 1062
    try:
        await User.query().create(id=10, name="secret")
        assert False
    except UniqueConstraintViolationException as e:
        assert e.sql == "INSERT INTO `users` (`id`, `name`) VALUES (?, ?)" and "secret" not in str(e)

async def test_create_uses_defaults():
    log = await ReviewLog.query().create(code="a", data=b"\x00'\xff")
    assert log.code == "a" and log.score == 1.5 and log.active and log.data == b"\x00'\xff"
    assert log.status == "new", "a column without a value gets MySQL's default"
    log = await ReviewLog.query().create(code="b", score=2.25, active=False, status="done")
    assert log.score == 2.25 and not log.active and log.data is None and log.status == "done"

async def test_create_reads_back_the_inserted_key():
    setting = await Setting.query().create(value="q")
    assert setting.id == 7 and setting.value == "q"
    zero = await Setting.query().create(id=0, value="z")
    assert zero.id == 0 and zero.value == "z"
    assert (await Setting.query().create(id=50)).id == 50
    locale = await Locale.query().create()
    assert locale.code == "" and locale.number == 1

async def test_quotes(db):
    for text in ("O'Brien", "\\' OR 1=1 -- ", "\"`?", "'; DROP TABLE users; -- "):
        user = await User.query().create(name=text)
        assert user.name == text
        found = await User.query().where("name", text).get()
        assert [u.id for u in found] == [user.id]

async def test_get_and_first(db):
    await db.execute("TRUNCATE users")
    assert len(await User.query().get()) == 0
    assert (await User.query().first()) is None
    await User.query().create(name="a")
    await User.query().create()
    users = await User.query().get()
    assert [u.id for u in users] == [1, 2]
    assert users[0].name == "a" and users[1].name is None
    second = await User.query().where("id", 2).first()
    assert second is not None and second.id == 2
    assert (await User.query().where("id", 99).first()) is None
    assert (await User.query().where("id", 1).where("name", "b").first()) is None
    assert [u.id for u in (await User.query().where("name", None).get())] == [2]
    assert [u.id for u in (await User.query().where("name", Param(None)).get())] == [2]
    assert [u.id for u in (await User.query().where("name", Param("a")).get())] == [1]

async def test_null_in_a_required_field(db):
    await db.execute("TRUNCATE posts")
    await db.execute("INSERT INTO posts (title) VALUES ('x')")
    try:
        await Post.query().get()
        assert False
    except ValueError as e:
        assert "user_id is NULL" in str(e)

async def seed(db):
    await db.execute("TRUNCATE users")
    await db.execute("TRUNCATE posts")
    for name in ("none", "one", "many"):
        await User.query().create(name=name)
    await Post.query().create(user_id=2, title="only")
    await Post.query().create(user_id=3, title="first")
    await Post.query().create(user_id=3, title="second")

def titles(user: User) -> list[str]:
    posts = user.posts
    assert posts is not None
    return sorted([str(p.title) for p in posts])

async def test_has_many(db):
    await seed(db)
    users = await User.query().with_(User.posts).get()
    assert [titles(u) for u in users] == [[], ["only"], ["first", "second"]]
    assert all(p.user_id == 3 for p in users[2].posts)
    assert (await User.query().first()).posts is None, "not loaded without with_"
    one = await User.query().with_(User.posts).where("id", 2).first()
    assert titles(one) == ["only"]
    assert len(await User.query().where("id", 99).with_(User.posts).get()) == 0

async def test_with_on_an_instance(db):
    await seed(db)
    user = await User.query().create()
    assert user.posts is None
    same = await user.with_(User.posts).get()
    assert same is user and titles(user) == []
    await Post.query().create(user_id=user.id, title="new")
    await user.with_(User.posts).get()
    assert titles(user) == ["new"]

async def test_belongs_to(db):
    await seed(db)
    await db.execute("INSERT INTO posts (user_id, title) VALUES (NULL, 'no key'), (99, 'no match')")
    posts = await PostWithUser.query().with_(PostWithUser.user).get()
    assert [str(p.user.name) if p.user is not None else "-" for p in posts] == ["one", "many", "many", "-", "-"]
    post = await PostWithUser.query().where("id", 1).first()
    assert post.user is None
    await post.with_(PostWithUser.user).get()
    assert post.user.id == 2

def ids(models) -> list[int]:
    return [m.id for m in models]

async def test_order_by(db):
    await db.execute("TRUNCATE users")
    for name in ("b", "a", "b", "c", "a"):
        await User.query().create(name=name)
    assert ids(await User.query().order_by("id").get()) == [1, 2, 3, 4, 5]
    assert ids(await User.query().order_by("id", "desc").get()) == [5, 4, 3, 2, 1]
    assert ids(await User.query().order_by("name").order_by("id").get()) == [2, 5, 1, 3, 4]
    assert ids(await User.query().order_by("name").order_by("id", "desc").get()) == [5, 2, 3, 1, 4]
    assert ids(await User.query().order_by("name", "desc").order_by("id").get()) == [4, 1, 3, 2, 5]
    assert ids(await User.query().where("name", "b").order_by("id", "desc").get()) == [3, 1]
    last = await User.query().order_by("id", "desc").first()
    assert last is not None and last.id == 5

async def test_limit_and_offset(db):
    query = User.query().order_by("id")
    assert ids(await query.limit(2).get()) == [1, 2]
    assert ids(await query.limit(2).offset(2).get()) == [3, 4]
    assert ids(await query.limit(2).offset(4).get()) == [5]
    assert ids(await query.limit(2).offset(99).get()) == []
    assert ids(await query.offset(3).get()) == [4, 5]
    assert ids(await query.limit(0).get()) == []
    largest = 9223372036854775807
    assert ids(await query.limit(largest).offset(4).get()) == [5]
    assert ids(await query.limit(largest).offset(largest).get()) == []
    assert ids(await query.where("name", "a").limit(1).offset(1).get()) == [5]
    third = await query.limit(2).offset(2).first()
    assert third is not None and third.id == 3
    assert (await query.offset(5).first()) is None

async def test_count(db):
    assert await User.query().count() == 5
    assert await User.query().where("name", "b").count() == 2
    assert await User.query().where("name", "z").count() == 0
    assert await User.query().where("name", None).count() == 0
    await User.query().create()
    assert await User.query().where("name", None).count() == 1
    page = User.query().with_(User.posts).order_by("name").limit(2).offset(4)
    assert await page.count() == 6, "counts the rows of all pages"
    await db.execute("TRUNCATE users")
    assert await User.query().count() == 0
    assert ids(await User.query().order_by("id").limit(2).offset(2).get()) == []

async def selects(db):
    return (await db.fetch("SHOW SESSION STATUS LIKE 'Com_select'"))[0].get_int(1)

async def test_page_with_relations(db):
    await seed(db)
    for n in range(20):
        await Post.query().create(user_id=n % 3 + 1, title=f"post {n}")
    query = PostWithUser.query().with_(PostWithUser.user).order_by("id", "desc").limit(10).offset(10)
    before = await selects(db)
    posts = await query.get()
    assert await selects(db) - before == 2, "one query for the page and one for its users"
    assert ids(posts) == list(range(13, 3, -1))
    assert all(p.user is not None and p.user.id == p.user_id for p in posts)
    assert await query.count() == 23
    users = await User.query().with_(User.posts).order_by("id", "desc").limit(1).offset(1).get()
    assert ids(users) == [2] and len(titles(users[0])) == 8
    last = await query.offset(0).first()
    assert last is not None and last.id == 23 and last.user is not None

async def names():
    return [str(u.name) if u.name is not None else "-" for u in await User.query().order_by("id").get()]

async def test_update_an_instance(db):
    await seed(db)
    user = await User.query().where("id", 2).with_(User.posts).first()
    assert await user.update(name="new") == 1
    assert user.name == "new" and user.id == 2 and titles(user) == ["only"]
    assert await names() == ["none", "new", "many"]
    post = await Post.query().where("id", 1).first()
    assert await post.update(title=None, user_id=3) == 1
    assert post.title is None and post.user_id == 3
    post = await Post.query().where("id", 1).first()
    assert post.title is None and post.user_id == 3

async def test_update_of_optional_fields(db):
    user = await User.query().where("id", 1).first()
    name: str | None = "given"
    await user.update(name=name)
    assert user.name == "given" and (await names())[0] == "given"
    name = None
    await user.update(name=name)
    assert user.name is None and (await names())[0] == "-"

async def test_update_an_instance_that_is_gone(db):
    user = await User.query().where("id", 1).first()
    await db.execute("DELETE FROM users WHERE id = 1")
    assert await user.update(name="late") == 0
    assert user.name is None, "the object keeps its values"
    assert await User.query().count() == 2

async def test_update_every_type():
    log = await ReviewLog.query().create(code="u", status="new")
    assert await log.update(score=3, active=False, data=b"\x00'\xff", status="it's \\ ? `x`") == 1
    for found in (log, await ReviewLog.query().where("code", "u").first()):
        assert found.score == 3.0 and not found.active and found.data == b"\x00'\xff"
        assert found.status == "it's \\ ? `x`"
    assert await ReviewLog.query().where("code", "a").count() == 1
    reading = await Reading.query().create()
    whole: int | None = 7
    await reading.update(value=whole)
    assert reading.value == 7.0 and (await Reading.query().first()).value == 7.0
    whole = None
    await reading.update(value=whole)
    assert reading.value is None and (await Reading.query().first()).value is None
    await reading.update(value=2)
    assert reading.value == 2.0 and (await Reading.query().first()).value == 2.0

async def test_update_a_query(db):
    await seed(db)
    assert await Post.query().where("user_id", 3).update(title="x") == 2
    assert [str(p.title) for p in await Post.query().order_by("id").get()] == ["only", "x", "x"]
    assert await Post.query().where("user_id", 3).where("id", 2).update(title=None) == 1
    assert await Post.query().where("title", None).update(title="was null", user_id=1) == 1
    assert await Post.query().where("title", "x").update(title="y") == 1, "the changed column is in where()"
    assert await Post.query().where("user_id", 99).update(title="z") == 0
    assert [str(p.title) for p in await Post.query().order_by("id").get()] == ["only", "was null", "y"]

async def test_update_counts_matched_rows(db):
    await seed(db)
    user = await User.query().where("id", 2).first()
    assert await user.update(name="one") == 1, "the same value"
    assert await User.query().where("name", "one").update(name="one") == 1
    assert await User.query().update_all(name="one") == 3, "one of them did not change"
    assert (await db.execute("UPDATE users SET name = ?", "one")).affected_rows == 0

async def test_matched_rows_in_other_languages():
    db = Database(host=os.getenv("DB_HOST", default="127.0.0.1"), port=int(os.getenv("DB_PORT", default="3306")),
                  password=os.getenv("DB_PASSWORD", default=""), database="xito_test", pool_size=1)
    for language in ("de_DE", "ja_JP", "ru_RU"):
        await db.execute("SET SESSION lc_messages = ?", language)
        reply = await db._run("UPDATE users SET name = 'one'")
        assert reply.matched_rows == 3 and reply.affected_rows == 0
        assert (await db._run("DELETE FROM users WHERE id = 99")).matched_rows == 0, "not the count of the update"
    db.close()

async def test_delete(db):
    await seed(db)
    user = await User.query().where("id", 2).first()
    assert await user.delete() == 1
    assert user.name == "one", "the object keeps its values"
    assert await user.delete() == 0
    assert ids(await User.query().order_by("id").get()) == [1, 3]
    assert await Post.query().where("user_id", 3).delete() == 2
    assert await Post.query().where("user_id", 3).delete() == 0
    assert ids(await Post.query().get()) == [1]
    log = await ReviewLog.query().where("code", "u").first()
    assert await log.delete() == 1
    assert await ReviewLog.query().where("code", "u").count() == 0

async def test_change_the_whole_table(db):
    await seed(db)
    assert await Post.query().update_all(title="all") == 3
    assert await Post.query().where("title", "all").count() == 3
    assert await Post.query().delete_all() == 3
    assert await Post.query().delete_all() == 0
    assert await Post.query().update_all(title="none") == 0

async def expect_refused(method: str, change):
    try:
        await change
        assert False
    except ValueError as e:
        assert str(e) == f"{method}() cannot follow with_(), order_by(), limit() or offset()", str(e)

async def test_queries_that_cannot_change_rows(db):
    await seed(db)
    for query in (User.query().where("id", 1).with_(User.posts), User.query().where("id", 1).order_by("id"),
                  User.query().where("id", 1).limit(0), User.query().where("id", 1).offset(1)):
        await expect_refused("update", query.update(name="x"))
        await expect_refused("delete", query.delete())
    for query in (User.query().with_(User.posts), User.query().order_by("id"), User.query().limit(1),
                  User.query().offset(1)):
        await expect_refused("update_all", query.update_all(name="x"))
        await expect_refused("delete_all", query.delete_all())
    assert await names() == ["none", "one", "many"]

async def test_foreign_keys():
    author = await Author.query().create(name="a")
    book = await Book.query().create(author_id=author.id, title="b")
    try:
        await author.delete()
        assert False
    except QueryException as e:
        assert e.code == 1451
    assert await Author.query().count() == 1 and await Book.query().count() == 1
    try:
        await book.update(author_id=99)
        assert False
    except QueryException as e:
        assert e.code == 1452
    assert book.author_id == author.id, "a failed update leaves the object"
    assert await book.delete() == 1 and await author.delete() == 1

async def test_numbers_do_not_match_text(db):
    await seed(db)
    for value in (Param(0), Param(0.0), Param(False)):
        try:
            User.query().where("name", value)
            assert False
        except TypeError as e:
            assert str(e) == "'name' of 'User' is text, so where() needs a str", str(e)
        try:
            ReviewLog.query().where("data", value)
            assert False
        except TypeError as e:
            assert str(e) == "'data' of 'ReviewLog' is bytes, so where() needs bytes or a str", str(e)
    await User.query().where("id", 1).update(name="0")
    assert await User.query().where("name", Param("0")).where("id", Param(1)).delete() == 1
    await ReviewLog.query().update_all(data=b"x")
    assert await ReviewLog.query().where("data", b"y").delete() == 0
    param: Param | None = Param(b"y")
    assert await ReviewLog.query().where("data", param).delete() == 0
    assert await ReviewLog.query().where("data", Param(b"x")).count() == await ReviewLog.query().where("data", "x").count()

async def delete_animal(animal: Animal):
    return await animal.delete()

async def update_animal(animal: Animal, name: str):
    return await animal.update(name=name, weight=2)

async def animal_names(db, table: str):
    return ",".join([row.get_str(0) for row in await db.fetch(f"SELECT name FROM {table} ORDER BY id")])

async def seed_animals(db):
    for table, columns in [("animals", "id INT PRIMARY KEY"), ("dogs", "id INT PRIMARY KEY, breed VARCHAR(20) NOT NULL DEFAULT 'pug'"),
                           ("young_dogs", "id INT PRIMARY KEY, breed VARCHAR(20) NOT NULL DEFAULT 'pug', age INT"),
                           ("chippeds", "id INT, chip VARCHAR(20) PRIMARY KEY"),
                           ("tagged_animals", "id INT PRIMARY KEY, tag VARCHAR(20), note VARCHAR(20)"),
                           ("cats", "id INT PRIMARY KEY")]:
        await db.execute(f"DROP TABLE IF EXISTS {table}")
        await db.execute(f"CREATE TABLE {table} ({columns}, name VARCHAR(20), weight DOUBLE, owner_id INT)")
        for id in (1, 2):
            key = f", chip = 'c{id}'" if table == "chippeds" else ""
            await db.execute(f"INSERT INTO {table} SET id = {id}, name = 'x{id}', weight = 1, owner_id = 1{key}")
    await db.execute("DROP TABLE IF EXISTS owners")
    await db.execute("CREATE TABLE owners (id INT PRIMARY KEY, name VARCHAR(20))")
    await db.execute("INSERT INTO owners VALUES (1, 'Ann')")

async def check_changes_its_own_row(db, T: type, table: str):
    await seed_animals(db)
    model = (await T.query().where("id", 1).first()).__val__()
    assert await update_animal(model, "new") == 1
    assert model.name == "new" and model.weight == 2.0
    assert await animal_names(db, table) == "new,x2", table
    held: Animal = model
    assert await held.rename("newer") == 1
    assert await animal_names(db, table) == "newer,x2", table
    animals = list[Animal]()
    animals.append(model)
    assert await animals[0].delete() == 1
    assert await animals[0].delete() == 0 and await update_animal(model, "gone") == 0
    assert model.name == "newer"
    assert await animal_names(db, table) == "x2", table
    for other in ("animals", "dogs", "young_dogs", "chippeds", "tagged_animals"):
        if other != table:
            assert await animal_names(db, other) == "x1,x2", f"{table} changed {other}"

async def test_a_model_held_as_its_parent(db):
    await check_changes_its_own_row(db, Animal, "animals")
    await check_changes_its_own_row(db, Dog, "dogs")
    await check_changes_its_own_row(db, Puppy, "young_dogs")
    await check_changes_its_own_row(db, Chipped, "chippeds")
    await check_changes_its_own_row(db, TaggedAnimal, "tagged_animals")

class Pet(Model):
    code: str = Field(primary_key=True)
    id: int

class Hamster(Pet):
    wheel: str | None

async def delete_pet(pet: Pet):
    return await pet.delete()

async def test_inherited_models(db):
    await seed_animals(db)
    dog = await Dog.query().create(id=3, name="Rex", owner_id=1)
    assert dog.breed == "mutt" and dog.weight == 1.5
    puppy = await Puppy.query().create(id=3, name="Pup", age=1)
    assert puppy.breed == "mutt" and puppy.age == 1 and await Puppy.query().count() == 3 and await Dog.query().count() == 3
    held: Animal = dog
    loaded = await held.with_(Animal.owner).get()
    assert loaded.owner.name == "Ann" and dog.owner.name == "Ann"
    assert (await Dog.query().where("id", 3).with_(Dog.owner).first()).owner.name == "Ann"
    assert await dog.update(breed="pug") == 1
    assert (await Dog.query().where("id", 3).first()).breed == "pug"

async def test_a_model_that_was_never_loaded():
    hamster = Hamster(code="a", id=1, wheel=None)
    try:
        await delete_pet(hamster)
        assert False
    except TypeError as e:
        assert "'Hamster'" in str(e) and "'Pet'" in str(e), str(e)

# Defined after the functions above were compiled for Animal.
class Cat(Animal):
    lives: int | None

async def test_a_model_defined_later(db):
    await seed_animals(db)
    await db.execute("ALTER TABLE cats ADD lives INT")
    cat = (await Cat.query().where("id", 1).first()).__val__()
    assert await update_animal(cat, "Tom") == 1 and await delete_animal(cat) == 1
    assert await animal_names(db, "cats") == "x2" and await animal_names(db, "animals") == "x1,x2"

async def rename(id: int, name: str):
    user = await User.query().where("id", id).first()
    return await user.update(name=name)

async def test_concurrent_changes(db):
    await db.execute("TRUNCATE users")
    await db.execute("TRUNCATE readings")
    for n in range(50):
        await User.query().create(name="old")
    changes = [asyncio.create_task(rename(n % 50 + 1, f"name {n % 50 + 1}")) for n in range(200)]
    for change in changes:
        assert await change == 1
    assert await names() == [f"name {n}" for n in range(1, 51)]
    await Reading.query().create()
    first = await Reading.query().first()
    second = await Reading.query().first()
    await asyncio.gather(first.update(value=1.5), second.update(note="kept"))
    reading = await Reading.query().first()
    assert reading.value == 1.5 and reading.note == "kept", "only the given fields are written"
    deletes = [asyncio.create_task(reading.delete()) for _ in range(20)]
    deleted = 0
    for delete in deletes:
        deleted += await delete
    assert deleted == 1

async def main():
    await test_no_database()
    db = Database(host=os.getenv("DB_HOST", default="127.0.0.1"), port=int(os.getenv("DB_PORT", default="3306")),
                  password=os.getenv("DB_PASSWORD", default=""), database="xito_test")
    Model.use(db)
    await create_tables(db)
    await test_create(db)
    await test_create_uses_defaults()
    await test_create_reads_back_the_inserted_key()
    await test_quotes(db)
    await test_get_and_first(db)
    await test_null_in_a_required_field(db)
    await test_has_many(db)
    await test_with_on_an_instance(db)
    await test_belongs_to(db)
    await test_order_by(db)
    await test_limit_and_offset(db)
    await test_count(db)
    await test_page_with_relations(db)
    await test_update_an_instance(db)
    await test_update_of_optional_fields(db)
    await test_update_an_instance_that_is_gone(db)
    await test_update_every_type()
    await test_update_a_query(db)
    await test_update_counts_matched_rows(db)
    await test_matched_rows_in_other_languages()
    await test_delete(db)
    await test_change_the_whole_table(db)
    await test_queries_that_cannot_change_rows(db)
    await test_foreign_keys()
    await test_numbers_do_not_match_text(db)
    await test_a_model_held_as_its_parent(db)
    await test_inherited_models(db)
    await test_a_model_that_was_never_loaded()
    await test_a_model_defined_later(db)
    await test_concurrent_changes(db)
    db.close()

test_table_names()
test_where_sql()
test_where_param_sql()
test_where_rejects_a_list_in_a_param()
test_where_checks_a_param_in_an_optional()
test_where_takes_a_union()
test_where_leaves_the_original_query()
test_order_and_limit_sql()
test_order_and_limit_keep_the_type_and_the_original_query()
test_negative_limit_and_offset()
IOLoop().run(main())
print("orm_test ok")
