"""Runs every test against the MySQL in DB_HOST, DB_PORT and DB_PASSWORD (user root).

Use the Python that Xito and `xitosql[dev]` are installed in. DB_RESTART is a
command that restarts that MySQL, for example `docker restart mysql`; without it
the restart test is skipped.
"""
import asyncio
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
import warnings

import aiomysql

TESTS = pathlib.Path(__file__).resolve().parent
XITO = pathlib.Path(sys.executable).parent / "xito"
DB = {"host": os.environ.setdefault("DB_HOST", "127.0.0.1"), "port": int(os.environ.setdefault("DB_PORT", "3306")),
      "password": os.environ.setdefault("DB_PASSWORD", ""), "user": "root", "autocommit": True}


def sql(*statements):
    async def run():
        conn = await aiomysql.connect(**DB)
        async with conn.cursor() as cursor:
            for statement in statements:
                await cursor.execute(statement)
            rows = await cursor.fetchall()
        await conn.ensure_closed()
        return rows
    return asyncio.run(run())


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def cutting_proxy():
    """Passes connections on to MySQL, but cuts every other one in the middle of a
    large result, at different places. Returns its port."""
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
            mysql = socket.create_connection((DB["host"], DB["port"]))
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
    """Sends requests from several clients. Returns (n, status, body) for each."""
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


def test_restart(program):
    """While MySQL restarts, no read fails and no write is saved twice."""
    sql("DROP TABLE IF EXISTS xito_test.writes", "CREATE TABLE xito_test.writes (n INT NOT NULL)")
    for workers in (1, 3):
        sql("TRUNCATE xito_test.writes")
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
        saved = [n for (n,) in sql("SELECT n FROM xito_test.writes")]
        assert len(saved) == len(set(saved)), "a write was saved twice"
        assert {n for n, status, _ in writes if status == 200} <= set(saved), "a confirmed write is missing"
        errors = [r for r in writes if r[1] != 200]
        # Only those already sent to MySQL when it stopped.
        assert len(errors) <= 5 * workers, f"{len(errors)} writes failed: {errors[:3]}"
        print(f"  {workers} workers: {len(reads)} reads, none failed; {len(writes)} writes, {len(errors)} failed")


def main():
    warnings.simplefilter("ignore", aiomysql.Warning)
    sql("CREATE DATABASE IF NOT EXISTS xito_test")
    silent = socket.create_server(("127.0.0.1", 0))
    os.environ.update(SILENT_PORT=str(silent.getsockname()[1]), CLOSED_PORT=str(free_port()),
                      CUTTING_PORT=str(cutting_proxy()))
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
        for name in ("bind_test", "database_test", "app_fixture"):
            run(XITO, "build", TESTS / f"{name}.py", "-o", f"{tmp}/{name}")
        for name in ("bind_test", "database_test"):
            check(f"{name} on CPython", lambda: run(sys.executable, TESTS / f"{name}.py"))
            check(f"{name} compiled", lambda: run(f"{tmp}/{name}"))
        check("workers", lambda: test_workers(f"{tmp}/app_fixture"))
        if "DB_RESTART" in os.environ:
            check("restart", lambda: test_restart(f"{tmp}/app_fixture"))
        else:
            print("SKIP restart: DB_RESTART is not set")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
