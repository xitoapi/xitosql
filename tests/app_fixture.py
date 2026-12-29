# An app with one pool per worker, used by run.py: PORT WORKERS
import os
import sys
from xito import PlainTextResponse, Route, Xito
from xitosql import Database, MySQLError

db = Database(host=os.getenv("DB_HOST", default="127.0.0.1"), port=int(os.getenv("DB_PORT", default="3306")),
              password=os.getenv("DB_PASSWORD", default=""), database="xito_test", pool_size=5, connect_timeout=30.0)

async def read(request):
    rows = await db.fetch("SELECT ? n, CONNECTION_ID() c", int(request.path_params["n"]))
    return PlainTextResponse(f"{rows[0].get_int('n')} {rows[0].get_int('c')}")

async def write(request):
    try:
        await db.execute("INSERT INTO writes (n) VALUES (?)", int(request.path_params["n"]))
    except MySQLError as e:
        return PlainTextResponse(str(e), status_code=503)
    return PlainTextResponse("saved")

Xito(routes=[Route("/read/{n:int}", read), Route("/write/{n:int}", write)]).run(
    port=int(sys.argv[1]), workers=int(sys.argv[2]))
