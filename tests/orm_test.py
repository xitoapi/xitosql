import os
from xito.loop import IOLoop
from xitosql import BelongsTo, Database, Field, HasMany, Model, MySQLError, Param, UniqueConstraintViolationException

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
    for table in ("users", "posts", "review_logs", "settings", "locales"):
        await db.execute(f"DROP TABLE IF EXISTS {table}")
    await db.execute("CREATE TABLE users (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100))")
    await db.execute("CREATE TABLE posts (id INT AUTO_INCREMENT PRIMARY KEY, user_id INT, title VARCHAR(100))")
    await db.execute("CREATE TABLE review_logs (code VARCHAR(20) PRIMARY KEY, score DOUBLE NOT NULL, "
                     "active BOOL NOT NULL, data BLOB, status VARCHAR(20) NOT NULL DEFAULT 'new')")

    await db.execute("CREATE TABLE settings (id INT PRIMARY KEY, value VARCHAR(20))")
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
    db.close()

test_table_names()
test_where_sql()
test_where_param_sql()
test_where_rejects_a_list_in_a_param()
test_where_leaves_the_original_query()
test_order_and_limit_sql()
test_order_and_limit_keep_the_type_and_the_original_query()
test_negative_limit_and_offset()
IOLoop().run(main())
print("orm_test ok")
