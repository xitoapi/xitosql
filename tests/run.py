import http.client
import os
import pathlib
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time

TESTS = pathlib.Path(__file__).resolve().parent
XITO = pathlib.Path(sys.executable).parent / "xito"
DB_HOST = os.environ.setdefault("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.setdefault("DB_PORT", "3306"))
os.environ.setdefault("DB_PASSWORD", "")


def sql(helper, *statements):
    output = subprocess.check_output([helper, *statements], text=True, timeout=60)
    return [int(line) for line in output.splitlines() if line]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def cutting_proxy():
    server = socket.create_server(("127.0.0.1", 0))

    def copy(source, target, limit):
        try:
            while limit > 0 and (data := source.recv(min(limit, 65536))):
                target.sendall(data)
                limit -= len(data)
        except OSError:
            pass
        for sock in (source, target):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def accept():
        count = 0
        while True:
            client = server.accept()[0]
            mysql = socket.create_connection((DB_HOST, DB_PORT))
            limit = 6000 + count * 997 % 40000 if count % 2 == 0 else 1 << 40
            count += 1
            threading.Thread(target=copy, args=(client, mysql, 1 << 40), daemon=True).start()
            threading.Thread(target=copy, args=(mysql, client, limit), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    return server.getsockname()[1]


def get(conn, path):
    conn.request("GET", path)
    response = conn.getresponse()
    return response.status, response.read().decode()


class App:
    def __init__(self, program, workers):
        self.port = free_port()
        self.process = subprocess.Popen([program, str(self.port), str(workers)], stdout=subprocess.DEVNULL)
        for _ in range(200):
            try:
                self.connect().connect()
                return
            except ConnectionRefusedError:
                time.sleep(0.05)
        raise AssertionError("the app did not start")

    def connect(self):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.process.kill()
        self.process.wait()


def load(app, clients, until, path):
    results = []

    def client(number):
        conn, n = app.connect(), number
        while not until(n):
            results.append((n, *get(conn, f"/{path}/{n}")))
            n += clients
    threads = [threading.Thread(target=client, args=(i,)) for i in range(clients)]
    for thread in threads:
        thread.start()
    return threads, results


def test_cpython_guard():
    result = subprocess.run(
        [sys.executable, "-c", "import xitosql"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0, "importing xitosql in CPython should fail"
    assert "ImportError" in result.stderr and "xito build" in result.stderr, result.stderr


MODELS = """
from xito.loop import IOLoop
from xitosql import BelongsTo, Field, HasMany, Model, Param, Params

class Post(Model):
    id: int
    user_id: int

class Audit(Model):
    id: int
    user_id: int
    delete: bool

class Tag(Model):
    code: str = Field(primary_key=True)

class User(Model):
    id: int = Field(default=None, primary_key=True)
    name: str | None
    email: str = ""
    active: bool = True
    photo: bytes | None
    {field}

async def main():
    {code}

IOLoop().run(main())
"""
MODEL_MISTAKES = [
    ("posts: list[Post] | None = HasMany(model=Post, foreign_key='owner_id', local_key='id')",
     "await User.query().get()", "'Post' has no field 'owner_id'"),
    ("posts: list[Post] | None = HasMany(model=Post, foreign_key='user_id', local_key='uuid')",
     "await User.query().get()", "'User' has no field 'uuid'"),
    ("post: Post | None = BelongsTo(model=Post, local_key='post_id', foreign_key='id')",
     "await User.query().get()", "'User' has no field 'post_id'"),
    ("posts: list[Post] | None = BelongsTo(model=Post, local_key='id', foreign_key='user_id')",
     "await User.query().get()", "BelongsTo loads one instance"),
    ("post: Post | None = HasMany(model=Post, foreign_key='user_id', local_key='id')",
     "await User.query().get()", "HasMany loads a list"),
    ("posts: list[Post] | None = HasMany(model=Post, foreign_key='user_id', local_key='name')",
     "await User.query().get()", "must have the same type"),
    ("", "await User.query().where('nam', 'x').get()", "'User' has no field 'nam'"),
    ("", "await User.query().where('id', [1, 2]).get()", "where() takes one value"),
    ("", "await User.query().where('name', 0).get()", "'name' of 'User' is text, so where() needs a str"),
    ("", "await User.query().where('photo', 0).delete()", "'photo' of 'User' is bytes, so where() needs bytes or a str"),
    ("", "await User.query().where('photo', 0.5).get()", "'photo' of 'User' is bytes, so where() needs bytes or a str"),
    ("", "await User.query().where('photo', False).update(name='x')",
     "'photo' of 'User' is bytes, so where() needs bytes or a str"),
    ("", "await User.query().where('name', Params('x')).get()", "where() takes one value of type str, bytes, int, float, bool, Param or None"),
    ("", "await User.query().where('photo', Params(Param(0))).delete()", "where() takes one value of type"),
    ("", "values: Params | None = Params(0); await User.query().where('id', values).get()", "where() takes one value of type"),
    ("", "await User.query().where('id', (1,)).get()", "where() takes one value of type"),
    ("", "await User.query().where('id', i32(1)).get()", "where() takes one value of type"),
    ("", "ids: list[int] | None = [1]; await User.query().where('id', ids).get()", "where() takes one value"),
    ("", "ids: int | list[int] = 1; await User.query().where('id', ids).get()", "where() takes one value"),
    ("", "value: int | str = 'x'; await User.query().where('photo', value).get()",
     "'photo' of 'User' is bytes, so where() needs bytes or a str"),
    ("", "value: int | None = 0; await User.query().where('name', value).get()",
     "'name' of 'User' is text, so where() needs a str"),
    ("audits: list[Audit] | None = HasMany(model=Audit, foreign_key='user_id', local_key='id')",
     "await User.query().get()", "'Audit' cannot have a field named 'delete', a method of Model"),
    ("update: bool", "await User.query().get()", "'User' cannot have a field named 'update', a method of Model"),
    ("delete: bool = False", "await User.query().create()", "'User' cannot have a field named 'delete', a method of Model"),
    ("token: str = Field(default='', primary_key=True)", "await User.query().create()",
     "'User' has two primary keys, 'id' and 'token', but can have only one"),
    ("def __init__(self): self.id = 1", "await User.query().first()",
     "'User' and its parents cannot have their own __init__"),
    ("", "user: Model = (await User.query().first()).__val__(); await user.delete()", "'Model' has no field 'id'"),
    ("", "await User.query().order_by('nam').get()", "'User' has no field 'nam'"),
    ("", "await User.query().order_by('id desc').get()", "'User' has no field 'id desc'"),
    ("posts: list[Post] | None = HasMany(model=Post, foreign_key='user_id', local_key='id')",
     "await User.query().order_by('posts').get()", "'User' has no field 'posts'"),
    ("", "await User.query().order_by('id', 'down').get()", "order_by() needs 'asc' or 'desc', not 'down'"),
    ("", "await User.query().create(nam='x')", "a name that is not a field of 'User'"),
    ("", "await User.query().with_(User.name).get()", "'User' has no relation 'name'"),
    ("", "print((await User.query().create()).nam)", "the model has no field 'nam'"),
    ("", "await (await User.query().first()).update(nam='x')", "update() got a value for a name that is not a field of 'User'"),
    ("", "await User.query().where('id', 1).update(name='x', nam='x')", "a name that is not a field of 'User'"),
    ("posts: list[Post] | None = HasMany(model=Post, foreign_key='user_id', local_key='id')",
     "await User.query().where('id', 1).update(posts=None)", "a name that is not a field of 'User'"),
    ("", "await (await User.query().first()).update()", "update() needs a value for at least one field"),
    ("", "await User.query().update_all()", "update() needs a value for at least one field"),
    ("", "await (await User.query().first()).update(id=2)", "update() cannot change 'id', the primary key of 'User'"),
    ("", "await User.query().where('id', 1).update(id=2)", "update() cannot change 'id', the primary key of 'User'"),
    ("", "await User.query().where('id', 1).update(email=None)", "'email' of 'User' cannot be None"),
    ("", "await User.query().where('id', 1).update(email=(await User.query().first()).name)",
     "'email' of 'User' cannot be None"),
    ("", "await User.query().where('id', 1).update(name=1)", "'name' of 'User' must be str"),
    ("", "await User.query().where('id', 1).update(active=1)", "'active' of 'User' must be bool"),
    ("", "await User.query().where('id', 1).update(name=['x'])", "'name' of 'User' must be str"),
    ("", "await User.query().update(name='x')", "update() needs where(); use update_all() to change every row"),
    ("", "await User.query().delete()", "delete() needs where(); use delete_all() to delete every row"),
    ("", "await User.query().where('id', 1).update_all(name='x')", "update_all() cannot follow where(); use update()"),
    ("", "await User.query().where('id', 1).delete_all()", "delete_all() cannot follow where(); use delete()"),
    ("", "await Tag.query().create()", "create() needs a value for 'code', the primary key of 'Tag'"),
]


def test_model_mistakes(tmp):
    for field, code, message in [("", "await User.query().get()", None), *MODEL_MISTAKES]:
        app = pathlib.Path(tmp, "mistake.py")
        app.write_text(MODELS.format(field=field, code=code))
        result = subprocess.run([XITO, "check", app], capture_output=True, text=True, timeout=120)
        if message is None:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0, f"should not compile: {field} {code}"
            assert message in result.stderr, f"expected {message!r} in: {result.stderr}"


def test_workers(program):
    for workers in (1, 3):
        with App(program, workers) as app:
            threads, results = load(app, 40, lambda n: n >= 4000, "read")
            for thread in threads:
                thread.join()
            assert len(results) == 4000
            assert all(status == 200 and body.split()[0] == str(n) for n, status, body in results)
            connections = {body.split()[1] for _, _, body in results}
            assert len(connections) <= 5 * workers, f"{len(connections)} connections"


def test_restart(program, helper):
    sql(helper, "DROP TABLE IF EXISTS xito_test.writes", "CREATE TABLE xito_test.writes (n INT NOT NULL)")
    for workers in (1, 3):
        sql(helper, "TRUNCATE xito_test.writes")
        done = threading.Event()
        with App(program, workers) as app:
            readers, reads = load(app, 20, lambda n: done.is_set(), "read")
            writers, writes = load(app, 10, lambda n: done.is_set(), "write")
            time.sleep(1)
            subprocess.run(shlex.split(os.environ["DB_RESTART"]), check=True, stdout=subprocess.DEVNULL)
            time.sleep(4)
            done.set()
            for thread in readers + writers:
                thread.join()
        failed = [r for r in reads if r[1] != 200]
        assert not failed, f"{len(failed)} of {len(reads)} reads failed: {failed[:3]}"
        saved = sql(helper, "SELECT n FROM xito_test.writes")
        assert len(saved) == len(set(saved)), "a write was saved twice"
        assert {n for n, status, _ in writes if status == 200} <= set(saved), "a confirmed write is missing"
        errors = [r for r in writes if r[1] != 200]
        assert len(errors) <= 5 * workers, f"{len(errors)} writes failed: {errors[:3]}"
        print(f"  {workers} workers: {len(reads)} reads, none failed; {len(writes)} writes, {len(errors)} failed")


def main():
    silent = socket.create_server(("127.0.0.1", 0))
    os.environ.update(
        SILENT_PORT=str(silent.getsockname()[1]),
        CLOSED_PORT=str(free_port()),
        CUTTING_PORT=str(cutting_proxy()),
    )
    failed = []

    def check(name, test):
        try:
            test()
            print("PASS", name, flush=True)
        except (AssertionError, subprocess.SubprocessError, OSError) as error:
            print("FAIL", name, error, flush=True)
            failed.append(name)

    def run(*command):
        subprocess.run(command, check=True, timeout=120)

    with tempfile.TemporaryDirectory() as tmp:
        for name in ("sql_fixture", "bind_test", "url_test", "row_test", "driver_test", "database_test", "orm_test", "app_fixture"):
            run(XITO, "build", TESTS / f"{name}.py", "-o", f"{tmp}/{name}")
        helper = f"{tmp}/sql_fixture"
        sql(helper, "CREATE DATABASE IF NOT EXISTS xito_test")
        check("cpython guard", test_cpython_guard)
        for name in ("bind_test", "url_test", "row_test", "driver_test", "database_test", "orm_test"):
            check(name, lambda name=name: run(f"{tmp}/{name}"))
        check("model mistakes", lambda: test_model_mistakes(tmp))
        check("workers", lambda: test_workers(f"{tmp}/app_fixture"))
        if "DB_RESTART" in os.environ:
            check("restart", lambda: test_restart(f"{tmp}/app_fixture", helper))
        else:
            print("SKIP restart: DB_RESTART is not set")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
