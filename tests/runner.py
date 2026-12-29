import asyncio
from xitosql.sql import bind, is_read

def run(coro):
    asyncio.run(coro)
