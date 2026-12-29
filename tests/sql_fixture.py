import os
import sys
from xito.loop import IOLoop
from xitosql import Database


async def main():
    db = Database(
        host=os.getenv("DB_HOST", default="127.0.0.1"),
        port=int(os.getenv("DB_PORT", default="3306")),
        password=os.getenv("DB_PASSWORD", default=""),
    )
    for statement in sys.argv[1:]:
        if statement.lstrip()[:6].upper() == "SELECT":
            for row in await db.fetch(statement):
                print(row.get_str("n"))
        else:
            await db.execute(statement)
    db.close()


IOLoop().run(main())
