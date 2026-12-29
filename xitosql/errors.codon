class MySQLError(Exception):
    """An error from MySQL. `code` is its number, or 0 if the driver raised it."""
    code: int

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code

class ConnectionLost(MySQLError):
    """The connection failed or could not be opened."""
    def __init__(self, message: str, code: int = 0):
        super().__init__(message, code)

class MySQLTimeout(MySQLError):
    def __init__(self, message: str):
        super().__init__(message, 0)

# Client errors for a connection that failed, then server errors sent just before
# the server closes one: shutdown, killed session, idle for too long.
_LOST = (2002, 2003, 2006, 2012, 2013, 2026, 2055, 1053, 3169, 4031)

def mysql_error(message: str, code: int) -> MySQLError:
    if code in _LOST:
        return ConnectionLost(message, code)
    return MySQLError(message, code)
